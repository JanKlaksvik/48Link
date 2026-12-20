//! The device on NCE1, the chip select with no controller: it answers
//! every address no configured chip claims (wiki:
//! hardware/memory-controller "Controller model (Giesselink)").
//!
//! Extension point: the 48SX and 48GX have mask ROM here; the 49G has a
//! 2 MB flash whose upper address lines come from the CE1 bank latch
//! (wiki: hardware/hp49g). A new device becomes a new variant; `read`
//! receives the latch so a banked device can pick its bank, and
//! [`Nce1::nibbles`] feeds the checksum that binds saved states to the
//! system image.

use super::Rom;
use super::flash::{Flash, ReadMode, sr};

/// What NCE1 drives.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Nce1 {
    /// Mask ROM read straight through the address lines. The caller has
    /// already applied model wiring such as the 48GX's DA19 (see
    /// `Hardware`); reads mirror modulo the ROM length.
    Rom(Rom),
    /// The 49G's 2 MB flash, read through the CE1 bank latch: the low
    /// view at #00000-#3FFFF, the high view at #40000-#7FFFF, both
    /// mirrored at #80000 (wiki: hardware/hp49g; see
    /// [`Flash::read_banked`]).
    Flash(Box<Flash>),
    /// The 39G/40G mask ROM, 1 MB, read through the CE1 bank latch as the
    /// 49G flash is: the same two views, with the bank number taken modulo
    /// the ROM's 8 banks (wiki: hardware/hp39g-40g "Memory map", inferred:
    /// a 4-bit high-view bank number sees banks 8-15 mirror 0-7, as Emu48
    /// mirrors ROMs smaller than 2 MB). No write path.
    BankedRom(Rom),
}

/// Size of the fixed part of a flash state blob: lock-bits u32, status
/// u8, read mode u8, WP# u8.
const FLASH_BLOB_HEADER: usize = 7;

impl Nce1 {
    /// The nibble at `addr` (20 bits, after any DA19 masking). `latch` is
    /// the CE1 bank latch (nibble address bits A1-A6 of the last latching
    /// read), unused by plain ROM.
    pub fn read(&self, addr: u32, latch: u8) -> u8 {
        let _ = latch;
        match self {
            Nce1::Rom(rom) => rom.read(addr),
            Nce1::Flash(f) => f.read_banked(addr, latch),
            Nce1::BankedRom(rom) => {
                // `Rom::read` mirrors modulo its length: banks 8-15 of a
                // 1 MB ROM repeat banks 0-7.
                rom.read(Flash::banked_address(addr, latch) as u32)
            }
        }
    }

    /// The device contents, one nibble per element. `Machine` checksums
    /// them once, at construction, so a saved state is bound to the image
    /// that was loaded, not to contents a flash later programs.
    pub fn nibbles(&self) -> &[u8] {
        match self {
            Nce1::Rom(rom) | Nce1::BankedRom(rom) => rom.as_slice(),
            Nce1::Flash(f) => f.nibbles(),
        }
    }

    /// Power-on / CPU reset of the device: the flash's command interface
    /// returns to read array with its write gate closed (datasheet 3.4;
    /// #11C is cleared by the reset too). ROM has nothing to reset.
    pub fn reset(&mut self) {
        if let Nce1::Flash(f) = self {
            f.reset();
            f.set_write_enabled(false);
        }
    }

    /// The flash chip, on the 49G.
    #[cfg(any(test, feature = "internals"))]
    pub fn flash(&self) -> Option<&Flash> {
        match self {
            Nce1::Flash(f) => Some(f),
            Nce1::Rom(_) | Nce1::BankedRom(_) => None,
        }
    }

    /// The write-enable line driven by #11C bit 3 (the 49G's flash write
    /// enable; wiki: hardware/hp49g "Controllers"). `Hardware` forwards
    /// every #11C write here. ROM ignores it.
    pub fn set_write_enabled(&mut self, enabled: bool) {
        match self {
            Nce1::Rom(_) | Nce1::BankedRom(_) => {
                let _ = enabled;
            }
            Nce1::Flash(f) => f.set_write_enabled(enabled),
        }
    }

    /// A read that the model routes from NCE3 to this device (the 49G's
    /// flash write path while write-enabled), or `None` when the device
    /// does not take it and NCE3's own memory answers.
    pub fn nce3_read(&self, addr: u32, latch: u8) -> Option<u8> {
        match self {
            Nce1::Rom(_) | Nce1::BankedRom(_) => {
                let _ = (addr, latch);
                None
            }
            Nce1::Flash(f) => Some(f.read(Flash::write_address(addr, latch))),
        }
    }

    /// A write that the model routes from NCE3 to this device; returns
    /// whether the device took it (otherwise NCE3's own memory does).
    pub fn nce3_write(&mut self, addr: u32, latch: u8, nibble: u8) -> bool {
        match self {
            Nce1::Rom(_) | Nce1::BankedRom(_) => {
                let _ = (addr, latch, nibble);
                false
            }
            Nce1::Flash(f) => {
                f.write_banked(addr, latch, nibble);
                true
            }
        }
    }

    /// A number that moves whenever the device's contents may have
    /// changed: the flash's change count; 0 for ROM, which never changes.
    pub fn generation(&self) -> u64 {
        match self {
            Nce1::Rom(_) | Nce1::BankedRom(_) => 0,
            Nce1::Flash(f) => f.generation(),
        }
    }

    /// Mutable device state for a saved state (e.g. programmed flash and
    /// lock bits). Empty for ROM.
    pub fn state_blob(&self) -> Vec<u8> {
        match self {
            Nce1::Rom(_) | Nce1::BankedRom(_) => Vec::new(),
            Nce1::Flash(f) => {
                let mut b = Vec::with_capacity(FLASH_BLOB_HEADER + super::flash::FLASH_BYTES);
                b.extend_from_slice(&f.lock_bits().to_le_bytes());
                b.push(f.status());
                b.push(mode_code(f.read_mode()));
                b.push(u8::from(f.wp_low()));
                b.extend(f.to_packed());
                b
            }
        }
    }

    /// Restore [`Nce1::state_blob`] output; an error names what is wrong
    /// and changes nothing.
    #[cfg(test)]
    pub fn load_state_blob(&mut self, blob: &[u8]) -> Result<(), &'static str> {
        let parsed = self.parse_state_blob(blob)?;
        self.commit_state_blob(parsed);
        Ok(())
    }

    /// Check [`Nce1::state_blob`] output against this device without
    /// changing it: what [`Nce1::commit_state_blob`] then installs (the
    /// flash chip it holds; nothing for a ROM). An error names what is
    /// wrong.
    pub fn parse_state_blob(&self, blob: &[u8]) -> Result<Option<Box<Flash>>, &'static str> {
        match self {
            Nce1::Rom(_) | Nce1::BankedRom(_) if blob.is_empty() => Ok(None),
            Nce1::Rom(_) | Nce1::BankedRom(_) => Err("ROM takes no NCE1 state"),
            Nce1::Flash(f) => {
                if blob.len() != FLASH_BLOB_HEADER + super::flash::FLASH_BYTES {
                    return Err("flash state has the wrong size");
                }
                let (head, image) = blob.split_at(FLASH_BLOB_HEADER);
                let mode = mode_from_code(head[5]).ok_or("unknown flash read mode")?;
                let wp_low = match head[6] {
                    0 => false,
                    1 => true,
                    _ => return Err("flash WP# not 0 or 1"),
                };
                // The model completes every operation at once, so a saved
                // chip is always ready and never suspended; anything else
                // would leave it busy for good.
                let status = head[4];
                if status & sr::READY == 0
                    || status & (sr::ERASE_SUSPENDED | sr::PROGRAM_SUSPENDED) != 0
                {
                    return Err("flash status not ready");
                }
                let mut chip = Flash::from_packed(image).map_err(|_| "flash image size")?;
                chip.set_lock_bits(u32::from_le_bytes([head[0], head[1], head[2], head[3]]));
                chip.restore_cui(head[4], mode);
                chip.set_wp_low(wp_low);
                chip.set_write_enabled(f.write_enabled());
                chip.follow(f);
                Ok(Some(Box::new(chip)))
            }
        }
    }

    /// Install what [`Nce1::parse_state_blob`] returned for this device.
    pub fn commit_state_blob(&mut self, parsed: Option<Box<Flash>>) {
        if let (Nce1::Flash(f), Some(chip)) = (self, parsed) {
            *f = chip;
        }
    }
}

fn mode_code(m: ReadMode) -> u8 {
    match m {
        ReadMode::Array => 0,
        ReadMode::Identifier => 1,
        ReadMode::Query => 2,
        ReadMode::Status => 3,
        ReadMode::ExtendedStatus => 4,
    }
}

fn mode_from_code(c: u8) -> Option<ReadMode> {
    Some(match c {
        0 => ReadMode::Array,
        1 => ReadMode::Identifier,
        2 => ReadMode::Query,
        3 => ReadMode::Status,
        4 => ReadMode::ExtendedStatus,
        _ => return None,
    })
}

