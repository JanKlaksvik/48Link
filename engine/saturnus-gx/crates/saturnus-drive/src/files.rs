//! The native hosts' files: ROMs and states read with a size cap, and
//! states and settings written whole (a temporary file renamed over the
//! old one). The page never names a file; the desktop app chooses them in
//! dialogs and the CLI takes them on its command line, and keeps the
//! auto-saved states in its data folder ([`StateDir`]).

use std::path::{Path, PathBuf};

use saturnus_core::Model;

/// Largest ROM file read: the largest image any model accepts (an unpacked
/// 49G, 4 MiB); anything longer is refused before it is read whole.
pub fn max_rom_file() -> u64 {
    Model::ALL
        .iter()
        .map(|m| 2 * m.rom_bytes() as u64)
        .max()
        .unwrap_or(0)
}

/// Largest state file read (the protocol's cap on a state,
/// `saturnus_host::protocol::MAX_STATE_BYTES`).
pub const MAX_STATE_FILE: u64 = saturnus_host::protocol::MAX_STATE_BYTES as u64;

/// Replace `path` with `bytes` so that it holds either the old content or
/// the new, never a part: write a temporary file beside it with `write`
/// (the seam tests use to fail a write), sync it, then rename it over
/// `path` (`rename` replaces an existing file on Windows too). On failure
/// the temporary file is removed and `path` is untouched.
pub fn write_atomic(
    path: &Path,
    bytes: &[u8],
    write: impl FnOnce(&mut std::fs::File, &[u8]) -> std::io::Result<()>,
) -> std::io::Result<()> {
    write_atomic_with(path, bytes, std::fs::OpenOptions::new(), write)
}

/// [`write_atomic`] with the temporary file opened through `opts` (a Unix
/// mode, say). The temporary file has a random name and is created with
/// `create_new`, which never follows a link planted at its name nor
/// reuses a file there: another local user who can write the directory
/// cannot redirect the write.
pub fn write_atomic_with(
    path: &Path,
    bytes: &[u8],
    mut opts: std::fs::OpenOptions,
    write: impl FnOnce(&mut std::fs::File, &[u8]) -> std::io::Result<()>,
) -> std::io::Result<()> {
    let dir = path
        .parent()
        .filter(|d| !d.as_os_str().is_empty())
        .unwrap_or(Path::new("."));
    let name = path.file_name().map_or_else(
        || std::ffi::OsString::from("state"),
        std::ffi::OsStr::to_os_string,
    );
    opts.write(true).create_new(true);
    let mut opened = None;
    for _ in 0..16 {
        let mut tmp_name = std::ffi::OsString::from(".");
        tmp_name.push(&name);
        tmp_name.push(format!(".{:016x}.tmp", random_u64()));
        let tmp = dir.join(tmp_name);
        match opts.open(&tmp) {
            Ok(f) => {
                opened = Some((f, tmp));
                break;
            }
            Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => {}
            Err(e) => return Err(e),
        }
    }
    let Some((mut f, tmp)) = opened else {
        return Err(std::io::Error::new(
            std::io::ErrorKind::AlreadyExists,
            "no free temporary file name",
        ));
    };
    let result = (|| {
        write(&mut f, bytes)?;
        f.sync_all()?;
        drop(f);
        std::fs::rename(&tmp, path)
    })();
    if result.is_err() {
        let _ = std::fs::remove_file(&tmp);
    }
    result?;
    sync_dir(dir);
    Ok(())
}

/// Make a rename in `dir` durable: on Unix the directory entry is flushed
/// as the file was. Best effort: the file is already in place, and some
/// directories cannot be opened or flushed (mode 0333, FUSE, SMB), which
/// must not report the write as failed. Windows has no directory handle
/// to flush (`MoveFileEx` is as durable as it gets there).
fn sync_dir(dir: &Path) {
    #[cfg(unix)]
    if let Ok(d) = std::fs::File::open(dir) {
        let _ = d.sync_all();
    }
    #[cfg(not(unix))]
    let _ = dir;
}

/// 64 random bits: std's hasher keys come from the OS random source.
fn random_u64() -> u64 {
    use std::hash::{BuildHasher as _, Hasher as _};
    let mut h = std::collections::hash_map::RandomState::new().build_hasher();
    h.write_u128(
        std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map_or(0, |d| d.as_nanos()),
    );
    h.finish()
}

/// Read `path` if it holds at most `cap` bytes; a longer file (or a
/// device that never ends) is refused after reading `cap + 1` bytes. The
/// error is the message for the user.
pub fn read_capped(path: &Path, cap: u64) -> Result<Vec<u8>, String> {
    use std::io::Read as _;
    let name = path
        .file_name()
        .map_or_else(String::new, |n| n.to_string_lossy().into_owned());
    let f = std::fs::File::open(path).map_err(|e| format!("cannot read {name}: {e}"))?;
    if f.metadata().is_ok_and(|m| m.is_file() && m.len() > cap) {
        return Err(format!("{name} is larger than {cap} bytes"));
    }
    let mut data = Vec::new();
    f.take(cap + 1)
        .read_to_end(&mut data)
        .map_err(|e| format!("cannot read {name}: {e}"))?;
    if data.len() as u64 > cap {
        return Err(format!("{name} is larger than {cap} bytes"));
    }
    Ok(data)
}

/// Where a native host keeps each model's auto-saved state (iteration 27,
/// `saturnus_host::protocol`'s `Output::Save`): one slot per model, apart
/// from the files the user saves states to.
pub trait StateStore: Send + 'static {
    /// The state kept for `model`, if any. A slot that cannot be read is
    /// none (the machine cold-boots); the error is the message to log.
    fn load(&self, model: &str) -> Result<Option<Vec<u8>>, String>;
    /// Keep `state` as `model`'s.
    fn save(&self, model: &str, state: &[u8]) -> Result<(), String>;
    /// Forget `model`'s state (a fresh start).
    fn clear(&self, model: &str) -> Result<(), String>;
}

/// [`StateStore`] over a directory: `<model>.auto.state`, written whole
/// ([`write_atomic`]), read with the state cap. The user's own saved
/// state (Save state, iteration 34) is beside it, `<model>.state`
/// ([`StateDir::saved_file`]), never the same file.
#[derive(Clone, Debug)]
pub struct StateDir(pub PathBuf);

impl StateDir {
    /// The file of `model`'s auto slot; an error for a name that is not a model's.
    fn file(&self, model: &str) -> Result<PathBuf, String> {
        self.named(model, "auto.state")
    }

    /// The file of `model`'s saved state (Save state, Load state); an
    /// error for a name that is not a model's.
    pub fn saved_file(&self, model: &str) -> Result<PathBuf, String> {
        self.named(model, "state")
    }

    /// [`StateDir::saved_file`], with its folder made first: on a fresh
    /// install the folder is not there until something is saved.
    pub fn saved_file_ready(&self, model: &str) -> Result<PathBuf, String> {
        let path = self.saved_file(model)?;
        std::fs::create_dir_all(&self.0)
            .map_err(|e| format!("cannot make {}: {e}", self.0.display()))?;
        Ok(path)
    }

    /// When `model`'s saved state was written, in ms since the Unix
    /// epoch; `None` when there is none.
    pub fn saved_at(&self, model: &str) -> Result<Option<u64>, String> {
        let path = self.saved_file(model)?;
        match std::fs::metadata(&path) {
            Ok(m) if m.is_file() => {
                let at = m
                    .modified()
                    .ok()
                    .and_then(|t| t.duration_since(std::time::UNIX_EPOCH).ok())
                    .map_or(0, |d| u64::try_from(d.as_millis()).unwrap_or(u64::MAX));
                Ok(Some(at))
            }
            Ok(_) => Ok(None),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(None),
            Err(e) => Err(format!("cannot read {}: {e}", path.display())),
        }
    }

    fn named(&self, model: &str, ext: &str) -> Result<PathBuf, String> {
        if !Model::ALL.iter().any(|m| m.name() == model) {
            return Err(format!("no model {model:?}"));
        }
        Ok(self.0.join(format!("{model}.{ext}")))
    }
}

impl StateStore for StateDir {
    fn load(&self, model: &str) -> Result<Option<Vec<u8>>, String> {
        let path = self.file(model)?;
        if !path.exists() {
            return Ok(None);
        }
        read_capped(&path, MAX_STATE_FILE).map(Some)
    }

    fn save(&self, model: &str, state: &[u8]) -> Result<(), String> {
        let path = self.file(model)?;
        std::fs::create_dir_all(&self.0)
            .map_err(|e| format!("cannot make {}: {e}", self.0.display()))?;
        write_atomic(&path, state, |f, b| {
            use std::io::Write as _;
            f.write_all(b)
        })
        .map_err(|e| format!("cannot write {}: {e}", path.display()))
    }

    fn clear(&self, model: &str) -> Result<(), String> {
        let path = self.file(model)?;
        match std::fs::remove_file(&path) {
            Ok(()) => Ok(()),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(()),
            Err(e) => Err(format!("cannot remove {}: {e}", path.display())),
        }
    }
}

