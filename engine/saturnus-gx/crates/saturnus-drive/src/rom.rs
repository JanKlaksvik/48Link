//! Loading ROM images with a size check. ROMs are never bundled (kb:
//! docs/clean-room-rule); `saturnus rom fetch` downloads them.

use std::path::Path;

use anyhow::{Context, Result, bail};
use saturnus_core::Model;

/// Read a ROM file and check its size for `model`. The checksum is
/// not enforced, so other ROM revisions of the same size load. A file
/// larger than any model's image (or a device that never ends) is refused
/// after reading one byte more, as the native hosts read ROMs
/// ([`crate::files::read_capped`]).
pub fn load(model: Model, path: &Path) -> Result<Vec<u8>> {
    let rom = crate::files::read_capped(path, crate::files::max_rom_file())
        .map_err(anyhow::Error::msg)
        .with_context(|| format!("cannot read ROM {}", path.display()))?;
    // The 49G, 39G and 40G also take their image unpacked (one nibble per
    // byte), the form of the 49G ROM 1.19-6 emulator image and of
    // hpcalc's `rom.39g`.
    if !model.accepts_rom_len(rom.len()) {
        let packed = model.rom_bytes();
        let intl = saturnus_core::INTL_17B_BYTES;
        let sizes = if model.accepts_rom_len(2 * packed) {
            format!("{packed} or {} bytes", 2 * packed)
        } else if model.accepts_rom_len(intl) {
            format!("{packed} or {intl} bytes")
        } else {
            format!("{packed} bytes")
        };
        bail!(
            "{} is {} bytes, but a ROM file for the {} is {sizes}",
            path.display(),
            rom.len(),
            model.name().to_uppercase()
        );
    }
    Ok(rom)
}

