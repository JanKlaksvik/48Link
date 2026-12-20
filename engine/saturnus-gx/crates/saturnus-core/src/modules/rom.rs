//! Read-only memory module (the NCE1 system ROM or a ROM card).

use std::sync::Arc;

/// A read-only nibble array. Reads are mirrored modulo its length. The
/// nibbles are shared: a cloned machine (the clock's rehearsal) shares its
/// ROM rather than copying it.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Rom {
    nibbles: Arc<[u8]>,
}

impl Rom {
    /// Builds a ROM from a packed image: each byte holds two nibbles, the
    /// nibble at the even address in the low half (wiki: emulators/emu48,
    /// "packed" images). The result has `2 * bytes.len()` nibbles.
    pub fn from_packed(bytes: &[u8]) -> Self {
        let nibbles = bytes.iter().flat_map(|&b| [b & 0xF, b >> 4]).collect();
        Self { nibbles }
    }

    /// Builds a ROM from one nibble per element; each value is masked to
    /// 4 bits.
    pub fn from_nibbles(mut nibbles: Vec<u8>) -> Self {
        for n in &mut nibbles {
            *n &= 0xF;
        }
        Self {
            nibbles: nibbles.into(),
        }
    }

    /// Reads the nibble at `addr`, mirrored modulo the ROM length. An empty
    /// ROM reads 0.
    pub fn read(&self, addr: u32) -> u8 {
        if self.nibbles.is_empty() {
            return 0;
        }
        self.nibbles[addr as usize % self.nibbles.len()]
    }

    /// The ROM contents, one nibble per element.
    pub fn as_slice(&self) -> &[u8] {
        &self.nibbles
    }
}

