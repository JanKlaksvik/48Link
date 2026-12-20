//! Private HP48GX revision R engine for 48Link.
mod control;
mod serial;

use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use anyhow::{Context, Result, ensure};
use clap::{Parser, Subcommand};
use saturnus_core::{Machine, Model};
use saturnus_drive::runner::{self, Runner};
use saturnus_drive::session::Session;
use saturnus_drive::script;
use saturnus_host::Emulator;
use serde_json::{Value, json};
use serial::{BridgeOptions, SerialPort, ServeHook};

const GX_R: &str = "de3a5a07b0f00640f4ba3599ea4092e9473113aad75c04bd03d3e37c059b5b33";

#[derive(Debug, Parser)]
#[command(name = "saturnus", version)]
struct Cli {
    #[command(subcommand)]
    command: Cmd,
}
#[derive(Debug, Subcommand)]
enum Cmd {
    /// Run locally supplied GX revision R firmware with private control.
    Run(Args),
}
#[derive(Debug, clap::Args)]
struct Args {
    #[arg(long, default_value = "48gx", value_parser = ["48gx"])]
    model: String,
    #[arg(long)]
    rom: PathBuf,
    #[arg(long)]
    keys: Option<PathBuf>,
    #[arg(long)]
    load: Option<PathBuf>,
    #[arg(long)]
    save: Option<PathBuf>,
    #[arg(long, value_parser = ["stdio"])]
    serial: String,
    /// Inherited unnamed Unix stream socket pair.
    #[arg(long)]
    control_fd: i32,
}
fn main() -> Result<()> {
    let Cmd::Run(args) = Cli::parse().command;
    let endpoint = control::private::Endpoint::inherited(args.control_fd)?;
    let rom = saturnus_drive::rom::load(Model::Hp48gx, &args.rom)?;
    let sha = saturnus_host::sha256::hex_digest(&rom);
    ensure!(sha == GX_R, "HP48GX revision R ROM checksum mismatch");
    let mut machine = Machine::new(Model::Hp48gx, &rom)?;
    if let Some(path) = &args.load {
        load_state(&mut machine, path)?;
    }
    let mut session = Session::new(machine, 0, false);
    if let Some(path) = &args.keys {
        let keys = script::parse(&std::fs::read_to_string(path)?)?;
        session.check_keys(&keys)?;
        for line in &keys {
            session.apply(line)?;
        }
    }
    let stop = Arc::new(AtomicBool::new(false));
    let flag = Arc::clone(&stop);
    ctrlc::set_handler(move || flag.store(true, Ordering::Relaxed))?;
    let opts = BridgeOptions { exit_on_disconnect: false, log: None, verbose: false };
    let (port, label) = SerialPort::open(&opts, Model::Hp48gx.clock_hz())?;
    eprintln!("serial bridged on {label}");
    let (tx, rx) = std::sync::mpsc::sync_channel(8);
    let mut runner = Runner::for_host(LogSink, "socketpair");
    runner.set_info(json!({
        "romSha256": sha,
        "romRevision": "R",
        "serial": label,
        "control": "socketpair",
    }));
    control::private::spawn(endpoint, tx.clone(), Arc::clone(&stop))?;
    let hook = ServeHook::new(stop, Some(port));
    let errors = hook.errors();
    runner.set_hook(Box::new(hook));
    let name = args.rom.file_name().unwrap_or_default().to_string_lossy();
    runner.start(Emulator::from_machine(session.machine), &name);
    let runner = runner.run(&rx);
    if let Some(error) = errors.lock().ok().and_then(|mut slot| slot.take()) {
        return Err(error.context("the serial bridge failed"));
    }
    let mut machine = runner.into_emulator().map(Emulator::into_machine)
        .context("the calculator stopped unexpectedly")?;
    machine.release_all_keys();
    if let Some(path) = &args.save {
        save_state(&machine, path)?;
    }
    Ok(())
}
/// Events of the machine thread while serving: errors and a halt go to
/// stderr; frames and keys have no viewer here.
#[derive(Debug)]
struct LogSink;

impl runner::Sink for LogSink {
    fn event(&self, msg: Value) {
        match msg["type"].as_str() {
            Some("error") => eprintln!("saturnus: {}", msg["message"].as_str().unwrap_or("?")),
            Some("status") => {
                if let Some(h) = msg["halted"].as_str() {
                    eprintln!("saturnus: {h}");
                }
            }
            _ => {}
        }
    }
}

fn load_state(m: &mut Machine, p: &Path) -> Result<()> {
    let data = saturnus_drive::files::read_capped(p, saturnus_drive::files::MAX_STATE_FILE)
        .map_err(anyhow::Error::msg)
        .with_context(|| format!("cannot read state {}", p.display()))?;
    m.load_state(&data)
        .with_context(|| format!("cannot load state {}", p.display()))
}

fn save_state(m: &Machine, p: &Path) -> Result<()> {
    write_atomic(p, &m.save_state()).with_context(|| format!("cannot write state {}", p.display()))
}

/// Replace `p` whole (never a half-written state or card; no link
/// followed at the temporary name). The user named `p`: a symlink there
/// is followed to the real file, which is replaced beside itself, and an
/// existing file keeps its permissions. (A dangling link is replaced.)
fn write_atomic(p: &Path, bytes: &[u8]) -> std::io::Result<()> {
    use std::io::Write as _;
    let real = std::fs::canonicalize(p).unwrap_or_else(|_| p.to_path_buf());
    let perms = std::fs::metadata(&real).ok().map(|m| m.permissions());
    saturnus_drive::runner::write_atomic(&real, bytes, |f, b| {
        f.write_all(b)?;
        match perms {
            Some(perms) => f.set_permissions(perms),
            None => Ok(()),
        }
    })
}

