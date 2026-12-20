//! The machine thread of the native hosts: a thin driver around the
//! protocol's state machine ([`saturnus_host::protocol::Engine`], shared
//! with the Web Worker), which owns the emulator, paces it and answers the
//! front end's protocol (`web/protocol.md`). Commands arrive on a channel,
//! events leave through a [`Sink`], replies through each command's own
//! channel; the thread blocks until the engine's next deadline or the next
//! command. Two hosts use it: the Tauri app (its window) and `saturnus
//! run` (the HTTP control API, with the serial bridge as a [`Hook`]).
//!
//! What the engine leaves to a native host is here: the files of `boot`,
//! `saveState`, `loadState`, `storeFile` and `fetchFile` that the host
//! chose ([`crate::files`]), and
//! the commands only the native hosts serve (`screen`, `info`, `model`,
//! `peek`, `poke`, `keyScript`), and the auto-saved states of a host that
//! keeps them ([`Runner::set_store`]: the desktop app), written by a
//! thread of their own ([`crate::save_writer`]). Key scripts run at once in emulated time
//! on this thread, as the CLI runs a key script, and reply when the
//! calculator is idle again; nothing else is served meanwhile. Sends
//! (`insert`, `run`, ...) run in the engine's turns, between other
//! commands.

use std::collections::HashMap;
use std::io::Write as _;
use std::path::Path;
use std::path::PathBuf;
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, AtomicU8, Ordering};
use std::sync::mpsc::{Receiver, RecvTimeoutError, Sender, TryRecvError};
use std::time::{Duration, Instant};

use saturnus_core::{Machine, Model};
use saturnus_host::host::{base64, model_for_rom, pack_bits};
use saturnus_host::protocol::{self, Clock, CommandKind, Engine, Output, Pacing, RunError};
use saturnus_host::{AnnunciatorFlags, Emulator};
use serde_json::{Value, json};

use crate::save_writer::{SaveWriter, log};
use crate::script;
use crate::session::{Limits, Session};

pub use crate::files::{
    MAX_STATE_FILE, StateDir, StateStore, max_rom_file, read_capped, write_atomic,
    write_atomic_with,
};
pub use saturnus_host::host::base64_decode;

/// The protocol version this host speaks.
pub const PROTOCOL: u64 = protocol::VERSION;
/// The 20-bit nibble address space every model's CPU sees.
pub const ADDRESS_SPACE: u32 = 0x10_0000;
/// Most nibbles one `peek` or `poke` reads or writes.
pub const MAX_MEM_NIBBLES: usize = 64 * 1024;
/// Wall time a key script or a send may take on the machine thread (it
/// runs in emulated time, much faster than real time while the calculator
/// waits for keys).
pub const SCRIPT_WALL_LIMIT: Duration = Duration::from_millis(protocol::WALL_LIMIT_MS as u64);

/// Where events go: the Tauri window, the CLI's log, or a test's
/// collector. Shared with the auto-saves' writer thread, which sends
/// `autoSaved` once a state has landed.
pub trait Sink: Send + Sync + 'static {
    /// Deliver one event (a protocol message with a `type`).
    fn event(&self, msg: Value);
}

/// What a [`Hook`] tells the loop after a turn.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Service {
    /// Nothing happened.
    Idle,
    /// Input reached the machine (serial bytes): a sleeping CPU must catch
    /// up its time and look at it.
    Input,
    /// Leave the loop ([`Runner::run`] returns).
    Stop,
}

/// What a [`Hook`]'s turn gets of the machine.
#[derive(Debug)]
pub enum Access<'a> {
    /// No ROM is loaded.
    NoMachine,
    /// A write through the Kermit server runs (a `/v1/memory` write): it
    /// owns the UART, so the hook leaves the machine alone, a serial
    /// bridge's peer waits in its socket, and a stop waits until the
    /// write is done (it is bounded by the write's wall-time limit).
    Busy,
    /// The machine, free.
    Machine(&'a mut Machine),
}

/// Work a host does beside the machine on its thread, between passes: the
/// CLI's serial bridge and its Ctrl-C. Called on every turn of the loop,
/// and at least every [`Hook::interval`] while the machine sleeps or is
/// stopped.
pub trait Hook: Send {
    /// One turn, with the machine if there is one and it is free.
    fn service(&mut self, machine: Access<'_>) -> Service;
    /// Longest the loop may block between two turns.
    fn interval(&self) -> Duration;
}

/// A command for the machine thread, with the channel for its reply when
/// the page asked for one.
#[derive(Debug)]
pub struct Request {
    /// The protocol message, as the page sent it. It never names a file.
    pub msg: Value,
    /// The file of a `boot`, `saveState` or `loadState`, chosen by the
    /// host (a native dialog), never by the page.
    pub file: Option<PathBuf>,
    /// Where the reply goes.
    pub reply: Option<Sender<Result<Value, String>>>,
    /// Lets the sender withdraw the command (the HTTP host after a
    /// timeout or a disconnect); `None` for hosts that always wait.
    pub ticket: Option<Arc<Ticket>>,
}

/// The reply error of a command withdrawn before the machine took it.
pub const CANCELLED: &str = "cancelled before it ran";

/// A command's state, shared by its sender and the machine thread, so a
/// sender that gives up knows for certain whether the command ran: either
/// the machine takes it first ([`Ticket::start`]) or the sender withdraws
/// it first ([`Ticket::cancel`]), never both.
#[derive(Debug, Default)]
pub struct Ticket {
    state: AtomicU8,
    /// Stops a running key script or send at its next slice or turn.
    abort: Arc<AtomicBool>,
}

const QUEUED: u8 = 0;
const STARTED: u8 = 1;
const WITHDRAWN: u8 = 2;

impl Ticket {
    /// A ticket for a command about to be queued.
    pub fn new() -> Arc<Self> {
        Arc::default()
    }

    /// The machine thread takes the command; `false` if it was withdrawn
    /// (it must then not run).
    pub fn start(&self) -> bool {
        self.state
            .compare_exchange(QUEUED, STARTED, Ordering::SeqCst, Ordering::SeqCst)
            .is_ok()
    }

    /// The sender gives up. `true`: the command did not run and never
    /// will. `false`: it has started; a key script or a send is then
    /// stopped at its next slice or turn (within about 50 emulated ms),
    /// anything else finishes, and its reply still comes.
    pub fn cancel(&self) -> bool {
        let withdrawn = self
            .state
            .compare_exchange(QUEUED, WITHDRAWN, Ordering::SeqCst, Ordering::SeqCst)
            .is_ok();
        if !withdrawn {
            self.abort.store(true, Ordering::SeqCst);
        }
        withdrawn
    }
}

/// Fields that name files: the page may not send them to this host.
const PATH_FIELDS: [&str; 2] = ["romPath", "path"];

/// Largest file `storeFile` reads.
pub const MAX_FILE: usize = saturnus_host::transfer::MAX_FILE_BYTES;

/// The file name of `path`, for replies (never the whole path: a reply
/// may reach the page).
fn file_name(path: &Path) -> String {
    path.file_name()
        .map(|n| n.to_string_lossy().into_owned())
        .unwrap_or_default()
}

/// The variable a file is stored as when the page named none: the file's
/// name without its extension (`PROG.hp` is `PROG`).
pub fn variable_name(path: &Path) -> String {
    path.file_stem()
        .map(|n| n.to_string_lossy().into_owned())
        .unwrap_or_default()
}

/// The wall clock, in ms since the runner started.
#[derive(Debug, Clone, Copy)]
struct Wall(Instant);

impl Clock for Wall {
    fn now_ms(&self) -> f64 {
        self.0.elapsed().as_secs_f64() * 1000.0
    }
}

/// A reply the engine still owes.
#[derive(Debug)]
struct Pending {
    reply: Sender<Result<Value, String>>,
    abort: Option<Arc<AtomicBool>>,
    /// `fetchFile` with a file the host chose: the fetched bytes go there.
    save: Option<PathBuf>,
}

fn str_field<'a>(msg: &'a Value, name: &str) -> Result<&'a str, String> {
    msg.get(name)
        .and_then(Value::as_str)
        .ok_or_else(|| format!("missing string field {name:?}"))
}

fn u64_field(msg: &Value, name: &str) -> Result<u64, String> {
    msg.get(name)
        .and_then(Value::as_u64)
        .ok_or_else(|| format!("missing number field {name:?}"))
}

/// A typed answer as the reply's JSON value.
fn value_of<T: serde::Serialize>(v: &T) -> Result<Value, String> {
    serde_json::to_value(v).map_err(|e| e.to_string())
}

/// An error as the reply's or event's message: the protocol's edge.
fn text(e: impl std::fmt::Display) -> String {
    e.to_string()
}

/// The machine thread's state.
pub struct Runner<S: Sink> {
    sink: Arc<S>,
    engine: Engine,
    clock: Wall,
    /// The host's name in `hello` and `info` ("tauri", "http").
    host: &'static str,
    /// What the host runs beside the machine.
    hook: Option<Box<dyn Hook>>,
    /// Fields the host adds to `info` (its endpoints, the ROM's hash).
    info_extra: serde_json::Map<String, Value>,
    /// Replies still owed, by the tag the engine knows them by.
    pending: HashMap<u64, Pending>,
    next_tag: u64,
    /// The abort flag of the command being handled, if its sender can
    /// withdraw it.
    abort: Option<Arc<AtomicBool>>,
    /// The writer of the auto-saved states, if this host keeps them.
    store: Option<SaveWriter>,
    /// The reply of the command being served waits for the queued saves
    /// (the page hidden: the window may be closing).
    flush_replies: bool,
}

impl<S: Sink> std::fmt::Debug for Runner<S> {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("Runner")
            .field("host", &self.host)
            .field("status", &self.engine.status())
            .finish_non_exhaustive()
    }
}

impl<S: Sink> Runner<S> {
    /// A runner with no machine yet, for the Tauri app.
    pub fn new(sink: S) -> Self {
        Self::for_host(sink, "tauri")
    }

    /// A runner with no machine yet for the host called `host`.
    pub fn for_host(sink: S, host: &'static str) -> Self {
        Self {
            sink: Arc::new(sink),
            engine: Engine::new(host, Pacing::NATIVE),
            clock: Wall(Instant::now()),
            host,
            hook: None,
            info_extra: serde_json::Map::new(),
            pending: HashMap::new(),
            next_tag: 0,
            abort: None,
            store: None,
            flush_replies: false,
        }
    }

    /// Keep the machine's state in `store` once it changed and settled,
    /// and boot each model with the state kept for it (iteration 27); a
    /// cold boot's "Try To Recover Memory?" is answered NO for the user.
    /// The writes run on a thread of their own ([`SaveWriter`]); an error
    /// if it cannot start.
    pub fn set_store(&mut self, store: Box<dyn StateStore>) -> std::io::Result<()> {
        let sink = Arc::clone(&self.sink);
        let writer = SaveWriter::spawn(
            store,
            Box::new(move |saved, result| match result {
                Ok(()) => sink.event(json!({
                    "type": "autoSaved",
                    "model": saved.model,
                    "cycles": saved.cycles,
                })),
                // The next change tries again.
                Err(e) => log(format_args!(
                    "saturnus: the {} state was not kept: {e}",
                    saved.model
                )),
            }),
        )?;
        self.store = Some(writer);
        self.engine.set_auto_save(true);
        self.engine.set_answer_recover(true);
        Ok(())
    }

    /// Run `hook` beside the machine (see [`Hook`]).
    pub fn set_hook(&mut self, hook: Box<dyn Hook>) {
        self.hook = Some(hook);
    }

    /// Fields `info` adds to its own (an object's fields; anything else
    /// is ignored).
    pub fn set_info(&mut self, extra: Value) {
        if let Value::Object(m) = extra {
            self.info_extra = m;
        }
    }

    /// Start running `emu`, a machine the host built from the ROM it was
    /// given (`rom_name` is the file's name, for `status` and `info`).
    pub fn start(&mut self, emu: Emulator, rom_name: &str) {
        self.engine.start(&self.clock, emu, rom_name);
        self.deliver();
    }

    /// The emulator, once [`Runner::run`] has returned.
    pub fn into_emulator(self) -> Option<Emulator> {
        self.engine.into_emulator()
    }

    /// One turn of the hook; `true` means stop. While a write runs through
    /// the Kermit server the hook gets [`Access::Busy`].
    fn service(&mut self) -> bool {
        let Some(hook) = self.hook.as_mut() else {
            return false;
        };
        let machine = if self.engine.transferring() {
            Access::Busy
        } else {
            match self.engine.emulator_mut() {
                Some(e) => Access::Machine(e.machine_mut()),
                None => Access::NoMachine,
            }
        };
        match hook.service(machine) {
            Service::Idle => false,
            Service::Stop => true,
            Service::Input => {
                self.engine.input(&self.clock);
                self.deliver();
                false
            }
        }
    }

    /// Serve `rx` until every sender is gone or the hook says stop; returns
    /// the runner, which still holds the machine, once the auto-saves
    /// given so far have landed.
    pub fn run(self, rx: &Receiver<Request>) -> Self {
        let runner = self.serve_all(rx);
        if let Some(w) = &runner.store {
            w.flush();
        }
        runner
    }

    fn serve_all(mut self, rx: &Receiver<Request>) -> Self {
        loop {
            if self.service() {
                return self;
            }
            self.check_abort();
            // The engine's next deadline and the hook's turn bound the wait.
            let now = self.clock.now_ms();
            let due = self
                .engine
                .deadline()
                .map(|d| Duration::from_secs_f64(((d - now) / 1000.0).max(0.0)));
            let wait = [due, self.hook.as_ref().map(|h| h.interval())]
                .into_iter()
                .flatten()
                .min();
            let req = match wait {
                Some(d) if d.is_zero() => match rx.try_recv() {
                    Ok(r) => Some(r),
                    Err(TryRecvError::Empty) => None,
                    Err(TryRecvError::Disconnected) => return self,
                },
                Some(d) => match rx.recv_timeout(d) {
                    Ok(r) => Some(r),
                    Err(RecvTimeoutError::Timeout) => None,
                    Err(RecvTimeoutError::Disconnected) => return self,
                },
                None => match rx.recv() {
                    Ok(r) => Some(r),
                    Err(_) => return self,
                },
            };
            match req {
                Some(req) => self.serve(req),
                None => {
                    self.engine.timer(&self.clock);
                    self.deliver();
                }
            }
        }
    }

    /// A send whose sender gave up is stopped.
    fn check_abort(&mut self) {
        let aborted = self
            .engine
            .sending()
            .and_then(|tag| self.pending.get(&tag))
            .and_then(|p| p.abort.as_ref())
            .is_some_and(|a| a.load(Ordering::SeqCst));
        if aborted {
            self.engine.cancel_send(&self.clock, "cancelled");
            self.deliver();
        }
    }

    /// Answer one request. The events the command caused go out before
    /// its reply (`web/protocol.md`): a caller that has the reply has the
    /// state. A withdrawn command (see [`Ticket`]) is answered
    /// [`CANCELLED`] without running.
    pub fn serve(&mut self, req: Request) {
        if let Some(t) = &req.ticket
            && !t.start()
        {
            if let Some(tx) = req.reply {
                let _ = tx.send(Err(CANCELLED.to_string()));
            }
            return;
        }
        self.abort = req.ticket.as_ref().map(|t| Arc::clone(&t.abort));
        // Hidden is the last moment before the window may close (the
        // desktop app's `save_before_close` waits for this reply): the
        // save it makes has landed before the reply goes.
        self.flush_replies = req.msg.get("cmd").and_then(Value::as_str) == Some("visibility")
            && req.msg.get("hidden").and_then(Value::as_bool) == Some(true);
        let tag = req.reply.map(|reply| {
            self.next_tag += 1;
            self.pending.insert(
                self.next_tag,
                Pending {
                    reply,
                    abort: self.abort.clone(),
                    save: None,
                },
            );
            self.next_tag
        });
        self.handle(&req.msg, req.file.as_deref(), tag);
        self.abort = None;
        self.deliver();
        self.flush_replies = false;
    }

    /// Hand the engine's output on: events to the sink, replies to their
    /// callers (a *bytes* field as base64).
    fn deliver(&mut self) {
        for out in self.engine.take_output() {
            match out {
                Output::Event(e) => {
                    if let Ok(v) = serde_json::to_value(&e) {
                        self.sink.event(v);
                    }
                }
                Output::Reply(r) => {
                    if self.flush_replies
                        && let Some(w) = &self.store
                    {
                        w.flush();
                    }
                    let Some(p) = self.pending.remove(&r.tag) else {
                        continue;
                    };
                    let result = match (r.result, r.bytes) {
                        (Ok(v), Some((field, bytes))) => {
                            with_bytes(v, field, &bytes, p.save.as_deref())
                        }
                        (result, _) => result,
                    };
                    let _ = p.reply.send(result);
                }
                Output::Save(saved) => self.keep(saved),
            }
        }
    }

    /// Hand an auto-saved state to the writer and go on; once it has
    /// landed the page hears `autoSaved`, a failure is logged
    /// ([`Runner::set_store`]).
    fn keep(&self, saved: protocol::Saved) {
        if let Some(w) = &self.store {
            w.save(saved);
        }
    }

    /// The state kept for `model`; a failure is logged and boots cold. It
    /// waits until the queued saves have landed, so the slot read is the
    /// newest. (`eprintln!` panics when stderr is closed, here on the
    /// machine thread: [`log`].)
    fn kept(&self, model: &str) -> Option<Vec<u8>> {
        let writer = self.store.as_ref()?;
        writer
            .with_store(|store| store.load(model))
            .unwrap_or_else(|e| {
                log(format_args!(
                    "saturnus: the kept {model} state cannot be read: {e}"
                ));
                None
            })
    }

    /// Forget the state kept for `model` (a fresh start that booted); it
    /// waits as [`Runner::kept`], so an older save never comes back over
    /// the empty slot.
    fn forget(&self, model: &str) {
        let Some(writer) = &self.store else {
            return;
        };
        if let Err(e) = writer.with_store(|store| store.clear(model)) {
            log(format_args!(
                "saturnus: the kept {model} state cannot be removed: {e}"
            ));
        }
    }

    /// One protocol command; `file` is the host's choice for the commands
    /// that need one.
    fn handle(&mut self, msg: &Value, file: Option<&Path>, tag: Option<u64>) {
        let clock = self.clock;
        if let Some(f) = PATH_FIELDS.iter().find(|f| msg.get(**f).is_some()) {
            let e = format!(
                "{f:?} is not accepted: a message never names a file, the host chooses them"
            );
            self.engine.answer(&clock, tag, Err(e.into()));
            return;
        }
        let cmd = match self.engine.admit(msg) {
            Ok(cmd) => cmd,
            Err(e) => {
                self.engine.answer(&clock, tag, Err(e));
                return;
            }
        };
        let result = match (cmd, file) {
            ("boot", file) => {
                let rom = file
                    .ok_or_else(|| "boot needs a file".to_string())
                    .and_then(|p| read_capped(p, max_rom_file()).map(|r| (p, r)));
                match rom.and_then(|r| str_field(msg, "model").map(|m| (r, m))) {
                    Ok(((path, rom), model)) => {
                        // A fresh start forgets the kept state; any other
                        // boot restores it.
                        let fresh = msg.get("fresh").and_then(Value::as_bool) == Some(true);
                        // The slot of the model that boots: a ROM that only
                        // fits another model boots that one, whose saves
                        // then land in its own slot.
                        let slot = model
                            .parse::<Model>()
                            .map_or(model, |m| model_for_rom(&rom, m).name());
                        // The machine it replaces is stored first, so the
                        // slot read is the newest and a fresh start's
                        // delete comes after it.
                        self.engine.save_now();
                        self.deliver();
                        let kept = if fresh { None } else { self.kept(slot) };
                        let name = file_name(path);
                        let booted = self
                            .engine
                            .boot_restoring(&clock, model, &rom, &name, kept.as_deref())
                            .map_err(text);
                        // Only a machine that booted replaces what is kept:
                        // a ROM that does not boot takes nothing with it.
                        if fresh && booted.is_ok() {
                            self.forget(slot);
                        }
                        booted.and_then(|b| {
                            if let Some(e) = &b.restore_error {
                                log(format_args!(
                                    "saturnus: the kept {} state did not load ({e}); cold boot",
                                    b.model
                                ));
                            }
                            value_of(&b)
                        })
                    }
                    Err(e) => Err(e),
                }
            }
            ("storeFile", Some(path)) => match read_capped(path, MAX_FILE as u64) {
                Ok(data) => {
                    let mut msg = msg.clone();
                    if msg.get("name").is_none() {
                        msg["name"] = json!(variable_name(path));
                    }
                    self.engine.command(&clock, &msg, Some(data), tag);
                    return;
                }
                Err(e) => Err(e),
            },
            ("fetchFile", Some(path)) => {
                if let Some(p) = tag.and_then(|t| self.pending.get_mut(&t)) {
                    p.save = Some(path.to_path_buf());
                }
                self.engine.command(&clock, msg, None, tag);
                return;
            }
            // A host slot names its model (the desktop app's `slot`): a
            // save of another model's machine would land in the wrong one.
            ("saveState", Some(_))
                if msg.get("model").and_then(Value::as_str).is_some_and(|m| {
                    self.engine
                        .status()
                        .model
                        .is_some_and(|running| running != m)
                }) =>
            {
                Err("the calculator running is not that model".to_string())
            }
            ("saveState", Some(path)) => self.engine.save_state().map_err(text).and_then(|state| {
                write_atomic(path, &state, |f, b| f.write_all(b))
                    .map_err(|e| format!("cannot write {}: {e}", path.display()))?;
                Ok(json!({"path": path.display().to_string()}))
            }),
            ("loadState", Some(path)) => read_capped(path, MAX_STATE_FILE).and_then(|data| {
                self.engine.load_state(&clock, &data).map_err(text)?;
                Ok(json!({"path": path.display().to_string()}))
            }),
            // The commands only the native hosts serve (`web/protocol.md`).
            (cmd, _) if cmd.parse::<CommandKind>().is_ok_and(|k| k.policy().native) => {
                self.native(cmd, msg)
            }
            _ => {
                self.engine.command(&clock, msg, None, tag);
                return;
            }
        };
        self.engine.answer(&clock, tag, result.map_err(Into::into));
    }

    /// The commands only the native hosts serve.
    fn native(&mut self, cmd: &str, msg: &Value) -> Result<Value, String> {
        match cmd {
            "screen" => self.screen(msg),
            "info" => Ok(self.info()),
            "model" => self.model_info(),
            "peek" => self.peek(msg),
            "poke" => self.poke(msg),
            "keyScript" => {
                let lines =
                    script::parse_keys(str_field(msg, "script")?).map_err(|e| format!("{e:#}"))?;
                self.with_session(|s| {
                    s.check_keys(&lines)?;
                    for line in &lines {
                        s.apply(line)?;
                    }
                    Ok(())
                })
            }
            other => Err(format!("unknown command {other:?}")),
        }
    }

    /// Run `f` on the machine in a [`Session`] (emulated time, as fast as
    /// the host can, at most [`SCRIPT_WALL_LIMIT`] of wall time) with every
    /// key released first; then follow the wall clock again from where it
    /// left the machine. Replies `{emulatedMs, warnings}`.
    fn with_session(
        &mut self,
        f: impl FnOnce(&mut Session) -> anyhow::Result<()>,
    ) -> Result<Value, String> {
        let limits = Limits {
            abort: self.abort.clone(),
            deadline: Some(Instant::now() + SCRIPT_WALL_LIMIT),
        };
        let clock = self.clock;
        self.engine
            .exclusive(&clock, |machine| {
                let mut s = Session::new(machine, 0, false);
                s.set_echo_warnings(false);
                s.set_limits(limits);
                let from = s.machine.cycles();
                let result = f(&mut s);
                if result.is_err() {
                    s.machine.release_all_keys();
                }
                let warnings = s.take_warnings();
                let ms = (s.machine.cycles() - from) as f64 * 1000.0
                    / f64::from(s.machine.model().clock_hz());
                let result = result
                    .map(|()| json!({"emulatedMs": ms, "warnings": warnings}))
                    .map_err(|e| RunError {
                        message: format!("{e:#}"),
                        halted: e.downcast_ref::<crate::session::Halted>().is_some(),
                    });
                (s.machine, result)
            })
            .map_err(text)
    }

    /// The display now: the `frame` event's fields plus `rows` (text, `#`
    /// dark, `.` light, as the CLI's `.txt` screens) and `displayOn`; with
    /// `png: true` a 1-bit PNG instead (`scale` 1-8), as base64.
    fn screen(&mut self, _msg: &Value) -> Result<Value, String> {
        let m = self.engine.emulator().map_err(text)?.machine();
        let fb = m.framebuffer();
        let (width, height) = (fb.pixels.width(), fb.pixels.height());
        let range = m.model().contrast_range();
        Ok(json!({
            "width": width,
            "height": height,
            "rows": fb.pixels.to_text().lines().collect::<Vec<_>>(),
            "pixels": base64(&pack_bits(&fb.pixels.pixels)),
            "annunciators": value_of(&AnnunciatorFlags(fb.annunciators))?,
            "contrast": fb.contrast,
            "contrastRange": [range.start(), range.end()],
            "contrastDefault": m.model().default_contrast(),
            "displayOn": m.display_on(),
        }))
    }

    /// The host, the machine and how it runs; the host's own fields
    /// ([`Runner::set_info`]) added.
    fn info(&self) -> Value {
        let s = self.engine.status();
        let m = self.engine.emulator().ok().map(Emulator::machine);
        let mut v = json!({
            "protocol": PROTOCOL,
            "host": self.host,
            "model": s.model,
            "romName": s.rom_name,
            "running": s.running,
            "halted": s.halted,
            "speed": s.speed,
            "loop": s.loop_state,
            "displayOn": m.map(Machine::display_on),
            "cycles": m.map(Machine::cycles),
        });
        if let Value::Object(m) = &mut v {
            for (k, x) in &self.info_extra {
                m.insert(k.clone(), x.clone());
            }
        }
        v
    }

    /// The running model: name, clock, display size, serial port and its
    /// keys (the `layout` result).
    fn model_info(&mut self) -> Result<Value, String> {
        let m = self.engine.emulator().map_err(text)?.machine();
        let model = m.model();
        let (width, height) = model.lcd_size();
        Ok(json!({
            "model": model.name(),
            "clockHz": model.clock_hz(),
            "width": width,
            "height": height,
            "hasSerial": model.has_serial(),
            "layout": value_of(&saturnus_host::layout::grid(model))?,
        }))
    }

    /// The `address` field and a length, checked against the address space
    /// and [`MAX_MEM_NIBBLES`].
    fn mem_range(msg: &Value, length: usize) -> Result<u32, String> {
        let address = u64_field(msg, "address")?;
        if address >= u64::from(ADDRESS_SPACE) {
            return Err(format!(
                "address #{address:X} is outside the address space (#00000-#FFFFF)"
            ));
        }
        if length == 0 || length > MAX_MEM_NIBBLES {
            return Err(format!(
                "length {length} is out of range: 1 to {MAX_MEM_NIBBLES} nibbles"
            ));
        }
        if address + length as u64 > u64::from(ADDRESS_SPACE) {
            return Err(format!(
                "#{address:X} + {length} nibbles runs past the end of the address space (#FFFFF)"
            ));
        }
        // Below 2^20, checked above.
        Ok(address as u32)
    }

    /// `length` nibbles from `address` through the current memory mapping,
    /// without side effects, as hex digits.
    fn peek(&mut self, msg: &Value) -> Result<Value, String> {
        let length = usize::try_from(u64_field(msg, "length")?).unwrap_or(usize::MAX);
        let address = Self::mem_range(msg, length)?;
        let m = self.engine.emulator().map_err(text)?.machine();
        let nibbles: String = (address..address + length as u32)
            .map(|a| char::from(b"0123456789ABCDEF"[usize::from(m.peek(a) & 0xF)]))
            .collect();
        Ok(json!({"address": address, "nibbles": nibbles}))
    }

    /// Write the hex digits `nibbles` from `address` on, as CPU writes
    /// through the current mapping (ROM ignores them, I/O registers react).
    fn poke(&mut self, msg: &Value) -> Result<Value, String> {
        let hex = str_field(msg, "nibbles")?;
        let address = Self::mem_range(msg, hex.len())?;
        let values: Vec<u8> = hex
            .chars()
            .map(|c| c.to_digit(16).map(|d| d as u8))
            .collect::<Option<_>>()
            .ok_or("nibbles must be hex digits")?;
        let clock = self.clock;
        self.engine.poke(&clock, address, &values).map_err(text)?;
        Ok(json!({"address": address, "length": values.len()}))
    }
}

/// Start the Tauri app's machine thread; commands go into the returned
/// sender.
pub fn spawn<S: Sink>(sink: S) -> std::io::Result<Sender<Request>> {
    spawn_with(sink, None)
}

/// [`spawn`], keeping the auto-saved states in `store` if given
/// ([`Runner::set_store`]).
pub fn spawn_with<S: Sink>(
    sink: S,
    store: Option<Box<dyn StateStore>>,
) -> std::io::Result<Sender<Request>> {
    let (tx, rx) = std::sync::mpsc::channel();
    let mut runner = Runner::new(sink);
    if let Some(store) = store {
        runner.set_store(store)?;
    }
    std::thread::Builder::new()
        .name("saturnus-machine".into())
        .spawn(move || drop(runner.run(&rx)))?;
    Ok(tx)
}

/// A reply `v` with its *bytes* field: written to `save` (the reply names
/// the file) or as base64 under `field`. A reply that is not an object has
/// nowhere to put them: an error, never a panic.
fn with_bytes(
    mut v: Value,
    field: &str,
    bytes: &[u8],
    save: Option<&Path>,
) -> Result<Value, String> {
    let Some(obj) = v.as_object_mut() else {
        return Err(format!("the reply has no room for its {field}: {v}"));
    };
    match save {
        Some(path) => {
            write_atomic(path, bytes, |f, b| f.write_all(b))
                .map_err(|e| format!("cannot write {}: {e}", file_name(path)))?;
            obj.insert("file".into(), json!(file_name(path)));
        }
        None => {
            obj.insert(field.into(), json!(base64(bytes)));
        }
    }
    Ok(v)
}

