#![cfg_attr(test, allow(clippy::unwrap_used, clippy::expect_used))]
//! What every front end of Saturnus needs around the core, with no
//! bindings, no I/O and no threads (it builds for `wasm32` like the core):
//! the browser's wasm bindings (`saturnus-web`), the desktop app and the
//! CLI's control API (through `saturnus-drive`'s runner) all use it.
//!
//! [`protocol::Engine`] is the front end's protocol (`web/protocol.md` in
//! the repository) with its pacing, implemented once for every host: it
//! takes commands and the host's clock, gives replies and events, and
//! says when it wants to be called again. A host only feeds it messages
//! and timer calls.
//!
//! [`Emulator`] owns one [`Machine`] and runs it in emulated milliseconds
//! ([`Emulator::run_ms`], [`Emulator::run_slice`]); it gives the display
//! as change-detected events ([`Emulator::frame_if_changed`],
//! [`host::Frame`]) and reads the user memory straight from RAM (48SX,
//! 48GX, 49G: [`Emulator::memory_tree`], [`Emulator::stack`],
//! [`Emulator::flags`]).
//!
//! - [`protocol`]: commands, replies, events, pacing, sends and the
//!   memory watch.
//! - [`host`]: the key queue that times presses and types letters in
//!   emulated time, and the change-detected `frame` and `keys` events of
//!   the front end's protocol (`web/protocol.md` in the repository).
//! - [`typing`]: typing text into the command line (`insert`, `run`,
//!   `replace`) in emulated time.
//! - [`transfer`]: the writes to the user memory (store, fetch, purge,
//!   rename, change directory, flags) as a hidden transaction with the
//!   ROM's Kermit server, in emulated time.
//! - [`layout`] and [`skins`]: each model's keys in their places and its
//!   drawn calculator.
//! - [`romid`]: ROM identification by SHA-256 ([`sha256`]) and size, and
//!   the assignment of ROM files to models.
//!
//! Answers are typed values (serializable where a front end needs them as
//! JSON); failures are the one [`Error`] type, shown to the user as its
//! message. The wasm bindings and the native runner convert both to the
//! protocol's JSON at their own edge.

pub mod clock;
mod error;
pub mod host;
pub mod layout;
pub mod menulabels;
pub mod protocol;
pub mod romid;
pub mod sha256;
pub mod skins;
pub mod transfer;
pub mod typing;
pub mod wire;

use saturnus_core::io::Key;
use saturnus_core::{Annunciators, LCD_HEIGHT, LCD_WIDTH, Lcd};
use saturnus_core::{Machine, Model};
use saturnus_objects::{Flags, NameTable, UserMemory, Variable, menus, softkeys};
use serde::ser::SerializeMap;
use std::sync::Arc;

pub use error::{Error, Result};

/// Bytes `framebuffer()` returns on the 131x64 models: one per pixel.
pub const FRAMEBUFFER_BYTES: usize = LCD_WIDTH * LCD_HEIGHT;

/// The pixels as one byte per pixel, row-major, 1 = dark.
pub fn pack_pixels(lcd: &Lcd) -> Vec<u8> {
    let mut out = Vec::with_capacity(lcd.width() * lcd.height());
    for row in &lcd.pixels {
        out.extend(row.iter().map(|&on| u8::from(on)));
    }
    out
}

/// The annunciators serialized as an object of booleans,
/// `{leftshift, rightshift, alpha, alert, busy, transmit, updown, battery,
/// g, rad, suspended}`: all eleven on every model, in
/// [`Annunciators::list`] order.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct AnnunciatorFlags(pub Annunciators);

impl serde::Serialize for AnnunciatorFlags {
    fn serialize<S: serde::Serializer>(&self, s: S) -> std::result::Result<S::Ok, S::Error> {
        let list = self.0.list();
        let mut map = s.serialize_map(Some(list.len()))?;
        for (name, on) in list {
            map.serialize_entry(name, &on)?;
        }
        map.end()
    }
}

/// The current directory and HOME's tree ([`Emulator::memory_tree`]).
#[derive(Clone, Debug, serde::Serialize)]
pub struct MemoryTree {
    /// The current directory, e.g. `["HOME", "A"]`.
    pub path: Vec<String>,
    /// HOME's variables, newest first, with sub-directories.
    pub variables: Vec<Variable>,
}

/// The emulated calculator.
#[derive(Debug)]
pub struct Emulator {
    machine: Machine,
    /// Fractional cycles owed by `run_ms` calls, so many short frames add
    /// up to exactly `clock_hz` cycles per emulated second.
    cycle_debt: f64,
    /// Key presses timed in emulated time (see [`host`]).
    queue: host::KeyQueue,
    /// What the last `frame` event showed.
    shown: Option<host::Frame>,
    /// The keys down in the last `keys` event.
    shown_keys: Option<Vec<&'static str>>,
    /// The ROM's command names with the ROM generation they were built
    /// at: built on the first object read, rebuilt when the ROM changed
    /// (the 49G's flash is written by storing a library in port 2).
    names: std::cell::RefCell<Option<(u64, Arc<NameTable>)>>,
    /// The ROM's built-in menus with the ROM generation they were read
    /// at (`None` inside: none found), read on the first menu event.
    menus: std::cell::RefCell<Option<(u64, Option<Arc<menus::Menus>>)>>,
    /// What the menu keys depended on at the last look
    /// ([`softkeys::signature`]), and the keys the last `menu` event
    /// gave.
    menu_seen: Option<[u32; 6]>,
    shown_menu: Option<Option<Vec<Option<softkeys::ShownKey>>>>,
    /// The key presses the queue had started at the last look: a press
    /// since may have changed what the signature does not see (ORDER,
    /// a variable rewritten in place).
    menu_presses: u64,
    /// Read the keys again at the next look whatever the signature says:
    /// a send or write ran, a state was loaded, memory poked.
    menu_dirty: bool,
    /// Send the next `menu` event even when it says what the last one
    /// did, `null` included ([`Emulator::reshow`]: the page and the hub
    /// may hold the keys of the machine as it was).
    menu_force: bool,
    /// A send typing into the command line (see [`typing`]).
    typing: Option<typing::Job>,
    /// A write through the Kermit server (see [`transfer`]).
    transfer: Option<transfer::Transfer>,
}

impl Emulator {
    /// Build `model` from its ROM image.
    pub fn new(model: Model, rom: &[u8]) -> Result<Self> {
        let machine = Machine::new(model, rom)?;
        Ok(Self {
            queue: host::KeyQueue::new(model),
            machine,
            cycle_debt: 0.0,
            shown: None,
            shown_keys: None,
            names: std::cell::RefCell::new(None),
            menus: std::cell::RefCell::new(None),
            menu_seen: None,
            shown_menu: None,
            menu_presses: 0,
            menu_dirty: true,
            menu_force: false,
            typing: None,
            transfer: None,
        })
    }

    /// Wrap a machine a native host built (and perhaps already ran), with
    /// an empty key queue; the next frame and keys are sent in full.
    pub fn from_machine(machine: Machine) -> Self {
        Self {
            queue: host::KeyQueue::new(machine.model()),
            machine,
            cycle_debt: 0.0,
            shown: None,
            shown_keys: None,
            names: std::cell::RefCell::new(None),
            menus: std::cell::RefCell::new(None),
            menu_seen: None,
            shown_menu: None,
            menu_presses: 0,
            menu_dirty: true,
            menu_force: false,
            typing: None,
            transfer: None,
        }
    }

    /// A copy of the machine to try something on (the clock's rehearsal):
    /// the same machine and the same fraction of a cycle owed, an empty
    /// key queue, no send or write.
    pub fn rehearsal(&self) -> Self {
        let mut e = Self::from_machine(self.machine.clone());
        e.cycle_debt = self.cycle_debt;
        e
    }

    /// The machine, for a native host that drives it directly (a key
    /// script) or keeps it after the emulator.
    pub fn into_machine(self) -> Machine {
        self.machine
    }

    /// The machine, mutably, for native hosts (the serial bridge, memory
    /// writes).
    pub fn machine_mut(&mut self) -> &mut Machine {
        &mut self.machine
    }

    /// Run `ms` emulated milliseconds; returns the cycles run.
    pub fn run_ms(&mut self, ms: f64) -> Result<f64> {
        if !ms.is_finite() || ms <= 0.0 {
            return Ok(0.0);
        }
        let want = ms * f64::from(self.machine.model().clock_hz()) / 1000.0 + self.cycle_debt;
        let whole = want.floor();
        if whole < 1.0 {
            self.cycle_debt = want;
            return Ok(0.0);
        }
        let start = self.machine.cycles();
        // `whole` is positive and far below 2^53 for any sane frame.
        let n = whole as u64;
        let result = self.machine.run_cycles(n);
        let ran = self.machine.cycles() - start;
        // The machine may overshoot by up to one instruction (or a SHUTDN
        // skip); carry that as a credit into the next call.
        self.cycle_debt = want - ran as f64;
        result?;
        Ok(ran as f64)
    }

    fn key(&self, name: &str) -> Result<Key> {
        Key::from_name(name).ok_or_else(|| format!("unknown key {name:?}").into())
    }

    /// Press the key named `name`.
    pub fn key_down(&mut self, name: &str) -> Result<()> {
        let k = self.key(name)?;
        Ok(self.machine.key_down(k)?)
    }

    /// Release the key named `name`.
    pub fn key_up(&mut self, name: &str) -> Result<()> {
        let k = self.key(name)?;
        Ok(self.machine.key_up(k)?)
    }

    /// Restore a state saved by `save_state` for the same model and ROM.
    /// The keys the state holds are its own; the host's queued and held
    /// presses (a shifted one too), and a send or a write in progress,
    /// belonged to the machine before and are dropped, so none of them
    /// plays into the loaded one. On error nothing changes.
    pub fn load_state(&mut self, data: &[u8]) -> Result<()> {
        self.machine.load_state(data)?;
        self.menu_dirty = true;
        self.cycle_debt = 0.0;
        self.queue.clear();
        self.typing = None;
        self.transfer = None;
        Ok(())
    }

    /// Emulated milliseconds the shut-down CPU will sleep before its next
    /// timer or UART event, so a host can stop stepping and set a timer
    /// instead; `None` while the CPU runs or has a wake condition pending.
    pub fn idle_ms(&self) -> Option<f64> {
        self.machine
            .idle_cycles()
            .map(|c| c as f64 * 1000.0 / f64::from(self.machine.model().clock_hz()))
    }

    /// The CPU cycles of one step of a send or a write that may take
    /// `ms` of emulated time (at least 1 ms).
    pub(crate) fn step_cycles(&self, ms: f64) -> u64 {
        let per_ms = f64::from(self.machine.model().clock_hz()) / 1000.0;
        (ms.max(1.0) * per_ms) as u64
    }

    /// The machine, for native callers and tests.
    pub fn machine(&self) -> &Machine {
        &self.machine
    }

    fn user_memory(&self) -> Result<UserMemory<'_>> {
        UserMemory::of(&self.machine).map_err(Into::into)
    }

    /// The ROM's command names, built on the first call and again
    /// whenever the ROM moved on ([`Machine::rom_generation`]).
    fn names(&self) -> Arc<NameTable> {
        let generation = self.machine.rom_generation();
        let mut cached = self.names.borrow_mut();
        match &*cached {
            Some((g, names)) if *g == generation => names.clone(),
            _ => {
                let names = Arc::new(NameTable::of(&self.machine));
                *cached = Some((generation, names.clone()));
                names
            }
        }
    }

    /// The ROM's built-in menus (48SX, 48GX, 49G; `None` elsewhere),
    /// read once per ROM generation as [`Emulator::names`] are.
    fn menus(&self) -> Option<Arc<menus::Menus>> {
        let generation = self.machine.rom_generation();
        let mut cached = self.menus.borrow_mut();
        match &*cached {
            Some((g, m)) if *g == generation => m.clone(),
            _ => {
                let names = self.names();
                let m = menus::read(self.machine.rom_nibbles(), &names).map(Arc::new);
                *cached = Some((generation, m.clone()));
                m
            }
        }
    }

    /// The six menu keys the screen shows now, read from RAM
    /// ([`softkeys::read`] on the 48SX, 48GX and 49G, [`menulabels::read`]
    /// on the 42S, 27S, 17BII, 17B, 19BII and 28S): `None` where they are
    /// not known (another model, another screen has the keyboard, a menu
    /// the ROM builds in RAM, no label boxes drawn).
    pub fn menu_keys(&self) -> Result<Option<Vec<Option<softkeys::ShownKey>>>> {
        if menulabels::reads(self.machine.model()) {
            return Ok(menulabels::read(&self.machine));
        }
        self.user_memory()?;
        let Some(defs) = self.menus() else {
            return Ok(None);
        };
        Ok(softkeys::read(&self.machine, &defs)?)
    }

    /// The `menu` event if the menu keys changed since the last one, else
    /// `None`; on the models [`Emulator::menu_keys`] reads, and to be
    /// called while the ROM waits for a key (its RAM is whole then). Cheap
    /// when nothing moved: on the 48SX, 48GX and 49G the keys are read
    /// again only when the menu, its page, the current directory, the
    /// variables, the stack or the screen's loop changed
    /// ([`softkeys::signature`]); the others' are a few nibbles and the
    /// LCD's label row, read each time.
    pub fn menu_if_changed(&mut self) -> Option<host::MenuKeys> {
        if menulabels::reads(self.machine.model()) {
            let keys = menulabels::read(&self.machine);
            return self.menu_news(keys);
        }
        self.user_memory().ok()?;
        if self.typing.is_some() || self.transfer.is_some() {
            self.menu_dirty = true;
            return None;
        }
        let seen = softkeys::signature(&self.machine).ok();
        let presses = self.queue.presses_started();
        let same = seen.is_some()
            && seen == self.menu_seen
            && presses == self.menu_presses
            && !self.menu_dirty
            && self.shown_menu.is_some();
        if same {
            return None;
        }
        self.menu_seen = seen;
        self.menu_presses = presses;
        self.menu_dirty = false;
        let keys = self.menu_keys().ok().flatten();
        self.menu_news(keys)
    }

    /// The `menu` event for `keys` read now, if they are news.
    fn menu_news(
        &mut self,
        keys: Option<Vec<Option<softkeys::ShownKey>>>,
    ) -> Option<host::MenuKeys> {
        let force = std::mem::take(&mut self.menu_force);
        // A page starts with no menu keys known: none is not news, unless
        // the machine changed under it (`menu_force`).
        if !force && self.shown_menu.as_ref().unwrap_or(&None) == &keys {
            self.shown_menu = Some(keys);
            return None;
        }
        self.shown_menu = Some(keys.clone());
        Some(host::MenuKeys { keys })
    }

    /// Why this model has no memory view (an aplet model, the 42S), or
    /// `None` for a model whose user memory can be read.
    pub fn memory_refusal(&self) -> Option<String> {
        self.user_memory().err().map(|e| e.to_string())
    }

    /// The current directory and HOME's tree.
    pub fn memory_tree(&self) -> Result<MemoryTree> {
        let u = self.user_memory()?;
        let path = u.current_path()?;
        let variables = u.tree()?;
        Ok(MemoryTree { path, variables })
    }

    /// The stack's typed levels, level 1 first, each object with the
    /// calculator's own `text` (`saturnus_objects::described`).
    pub fn stack(&self) -> Result<Vec<serde_json::Value>> {
        let names = self.names();
        let levels = self.user_memory()?.with_names(&names).stack_described()?;
        Ok(levels)
    }

    /// The stack's depth and level 1 (`{depth, level1}`, `level1` null on
    /// an empty stack), level 1 described as [`Emulator::stack`]'s are,
    /// the other levels not decoded.
    pub fn stack_top(&self) -> Result<serde_json::Value> {
        let names = self.names();
        let (depth, level1) = self.user_memory()?.with_names(&names).stack_top()?;
        Ok(serde_json::json!({"depth": depth, "level1": level1}))
    }

    /// The flags (`{system, user, set}` in JSON).
    pub fn flags(&self) -> Result<Flags> {
        Ok(self.user_memory()?.flags()?)
    }

    /// The typed object at `address` (a variable's `address`), with the
    /// calculator's own `text` on it and on every object inside.
    pub fn object_at(&self, address: u32) -> Result<serde_json::Value> {
        let names = self.names();
        let obj = self
            .user_memory()?
            .with_names(&names)
            .object_described(address)?;
        Ok(obj)
    }

    /// A counter that moves whenever a variable, the current directory,
    /// the stack or a flag changes.
    pub fn memory_changes(&self) -> Result<u64> {
        Ok(self.user_memory()?.change_counter()?)
    }
}

impl Emulator {
    /// The emulated model.
    pub fn model(&self) -> Model {
        self.machine.model()
    }

    /// The whole machine state (binds to this model and ROM).
    pub fn save_state(&self) -> Vec<u8> {
        self.machine.save_state()
    }

    /// Hardware reset; RAM is kept.
    pub fn reset(&mut self) {
        self.machine.reset();
    }

    /// CPU cycles since power-on (exact below 2^53).
    pub fn cycles(&self) -> f64 {
        self.machine.cycles() as f64
    }

    /// Emulated milliseconds since power-on.
    pub fn emulated_ms(&self) -> f64 {
        self.machine.cycles() as f64 * 1000.0 / f64::from(self.machine.model().clock_hz())
    }

    /// True while the CPU sleeps in SHUTDN.
    pub fn is_shutdown(&self) -> bool {
        self.machine.is_shutdown()
    }
}


// The README (the crate's page on crates.io) compiles as a doctest.
#[cfg(doctest)]
#[doc = include_str!("../README.md")]
struct ReadmeDoctests;
