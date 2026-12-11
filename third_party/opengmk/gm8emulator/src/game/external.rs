pub(super) mod audio_emu;
pub mod dll;
mod dummy;
pub(super) mod gm82;
pub mod win32;
mod wow64;

use crate::{game::log_text, gml, types::ID};
use serde::{Deserialize, Serialize};
use std::{collections::HashSet, path::Path};

#[cfg(not(all(target_os = "windows", target_arch = "x86")))]
use dummy as native;
#[cfg(all(target_os = "windows", target_arch = "x86"))]
use win32 as native;

#[cfg(all(target_os = "windows", target_arch = "x86"))]
use dummy as ipc;
#[cfg(not(all(target_os = "windows", target_arch = "x86")))]
use wow64 as ipc;

pub use native::NativeExternal;

pub(super) enum Call {
    Dummy(gml::Value),
    Emulated(audio_emu::Library),
    Gm82(gm82::Library),
    Native(NativeExternal),
    Ipc(ipc::IpcExternal),
}

pub(super) struct External {
    pub call: Call,
    pub signature: dll::ExternalSignature,
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn external_audio_rebuilds_legacy_dummy_calls_under_isolation() {
        let mut manager = ExternalManager::new(true, true, true);
        let signatures = [
            (r"assets\GMFMODSimple.DLL", "FMODinit", dll::ValueType::Real, audio_emu::Library::Fmod),
            (r"gm_tgm82snd\GM82SND.DLL", "FMODinit", dll::ValueType::Real, audio_emu::Library::Fmod),
            ("plugins/SSound.dll", "SS_Init", dll::ValueType::Str, audio_emu::Library::SuperSound),
            (r"plugins\SUPERSOUND.dll", "SS_Init", dll::ValueType::Str, audio_emu::Library::SuperSound),
        ];
        for (dll, symbol, type_return, library) in signatures {
            let id = manager.define(dll::ExternalSignature {
                dll: dll.into(), symbol: symbol.into(), call_conv: dll::CallConv::Stdcall,
                type_return, type_args: Vec::new(),
            }).unwrap();
            assert!(matches!(manager.get_external(id).unwrap().call, Call::Emulated(actual) if actual == library));
        }
        let mut state = manager.save_state();
        state.placeholders = vec![Some(0.into()); signatures.len()];
        manager.load_state(state);
        for (id, (_, _, _, library)) in signatures.into_iter().enumerate() {
            assert!(matches!(manager.get_external(id as i32).unwrap().call, Call::Emulated(actual) if actual == library));
        }
        assert!(manager.reported_stubs.is_empty());
    }

    #[test]
    fn standard_gm82_declarations_restore_as_emulated() {
        let mut manager = ExternalManager::new(false, true, true);
        let id = manager.define(dll::ExternalSignature {
            dll: "extensions/GM82NET.DLL".into(), symbol: "buffer_create".into(),
            call_conv: dll::CallConv::Stdcall, type_return: dll::ValueType::Real, type_args: Vec::new(),
        }).unwrap();
        let mut state = manager.save_state();
        assert!(!state.has_unemulated_declarations());
        state.placeholders = vec![Some(0.into())];
        let mut cold = ExternalManager::new(false, true, true);
        cold.load_state(state);
        assert!(matches!(cold.get_external(id).unwrap().call, Call::Gm82(gm82::Library::Buffer)));
    }
}

pub struct ExternalManager {
    externals: Vec<Option<External>>,
    dummy_audio: bool,
    mute: bool,
    isolated: bool,
    reported_stubs: HashSet<String>,
    pub(super) gm82: gm82::State,

    native_manager: native::NativeManager,
    ipc_manager: ipc::IpcManager,
}

#[derive(Clone, Serialize, Deserialize)]
pub struct ExternalState {
    signatures: Vec<Option<dll::ExternalSignature>>,
    #[serde(skip)]
    pub placeholders: Vec<Option<gml::Value>>,
    #[serde(skip)]
    pub(super) gm82: gm82::Snapshot,
}

impl ExternalState {
    pub fn has_unemulated_declarations(&self) -> bool {
        self.signatures.iter().flatten().any(|signature| emulated_call(&signature.dll).is_none())
    }
}

fn default_value(value_type: dll::ValueType) -> gml::Value {
    match value_type {
        dll::ValueType::Real => 0.into(),
        dll::ValueType::Str => "".into(),
    }
}

fn emulated_call(dll: &str) -> Option<Call> {
    audio_emu::Library::from_dll(dll).map(Call::Emulated)
        .or_else(|| gm82::Library::from_dll(dll).map(Call::Gm82))
}

impl ExternalManager {
    pub fn new(dummy_audio: bool, mute: bool, isolated: bool) -> Self {
        Self {
            externals: Vec::new(),
            dummy_audio,
            mute,
            isolated,
            reported_stubs: HashSet::new(),
            gm82: gm82::State::default(),
            native_manager: native::NativeManager::new(),
            ipc_manager: ipc::IpcManager::new(),
        }
    }

    fn make_call(&mut self, signature: &dll::ExternalSignature) -> Result<Call, String> {
        if let Some(call) = emulated_call(&signature.dll) {
            return Ok(call);
        }
        let disabled = if self.isolated { "registry_isolation" } else if self.mute { "mute" } else { "compatibility" };
        if let Some(dummy) = self.should_dummy(signature) {
            self.report_stub(signature, disabled);
            return Ok(Call::Dummy(dummy));
        }
        // Native libraries can produce audio or access the real registry independently of GML.
        if self.mute || self.isolated {
            self.report_stub(signature, disabled);
            return Ok(Call::Dummy(default_value(signature.type_return)));
        }
        if cfg!(all(target_os = "windows", target_arch = "x86")) {
            Ok(Call::Native(self.native_manager.define(&signature)?))
        } else {
            match self.ipc_manager.define(signature)? {
                Some(external) => Ok(Call::Ipc(external)),
                None => {
                    self.report_stub(signature, "missing_bridge");
                    Ok(Call::Dummy(default_value(signature.type_return)))
                },
            }
        }
    }

    fn report_stub(&mut self, signature: &dll::ExternalSignature, reason: &str) {
        let dll = Path::new(&signature.dll).file_name().and_then(|name| name.to_str()).unwrap_or(&signature.dll);
        if self.reported_stubs.insert(dll.to_ascii_lowercase()) {
            eprintln!("[EXT_DLL_STUB] reason={reason} dll={}", log_text(dll));
        }
    }

    pub fn define(&mut self, signature: dll::ExternalSignature) -> Result<ID, String> {
        let external = External { call: self.make_call(&signature)?, signature };
        if let Some((id, cell)) = self.externals.iter_mut().enumerate().find(|(_, o)| o.is_none()) {
            *cell = Some(external);
            Ok(id as ID)
        } else {
            let id = self.externals.len();
            self.externals.push(Some(external));
            Ok(id as ID)
        }
    }

    pub(super) fn get_external(&self, id: i32) -> Option<&External> {
        id.try_into().ok().and_then(|id: usize| self.externals.get(id).map(Option::as_ref).flatten())
    }

    pub fn call_native(&mut self, id: usize, args: &[dll::Value]) -> gml::Value {
        match &self.externals[id].as_ref().unwrap().call {
            Call::Native(ext) => self.native_manager.call(ext, args).into(),
            _ => unreachable!(),
        }
    }

    pub fn call_ipc(&mut self, id: usize, args: &[dll::Value]) -> gml::Value {
        let external = self.externals[id].as_mut().unwrap();
        let Call::Ipc(handle) = &external.call else { unreachable!() };
        match self.ipc_manager.call(handle, args) {
            Ok(value) => value.into(),
            Err(err) => {
                eprintln!("external {}!{}: {err}; returning defaults", external.signature.dll, external.signature.symbol);
                let value = default_value(external.signature.type_return);
                if let Call::Ipc(handle) = std::mem::replace(&mut external.call, Call::Dummy(value.clone())) {
                    self.ipc_manager.free(handle);
                }
                value
            },
        }
    }

    pub fn free(&mut self, dll: &str) {
        for option in &mut self.externals {
            if let Some(external) = option.as_ref() {
                if external.signature.dll.eq_ignore_ascii_case(dll) {
                    // ipc externals need the manager so free those with that
                    match option.take().unwrap().call {
                        Call::Ipc(e) => self.ipc_manager.free(e),
                        _ => (),
                    }
                }
            }
        }
    }

    pub fn save_state(&self) -> ExternalState {
        let signatures = self.externals.iter().map(|o| o.as_ref().map(|e| e.signature.clone())).collect();
        let mut placeholders: Vec<_> = self.externals.iter().map(|slot| match slot.as_ref().map(|e| &e.call) {
            Some(Call::Dummy(value)) => Some(value.clone()),
            _ => None,
        }).collect();
        if placeholders.iter().all(Option::is_none) {
            placeholders.clear();
        }
        ExternalState { signatures, placeholders, gm82: self.gm82.snapshot() }
    }

    pub fn load_state(&mut self, state: ExternalState) {
        self.gm82.restore(state.gm82);
        let mut placeholders = state.placeholders.into_iter();
        let restored = state.signatures.into_iter().map(|slot| {
            let placeholder = placeholders.next().flatten();
            slot.map(|signature| {
                let call = if let Some(call) = emulated_call(&signature.dll) {
                    call
                } else if let Some(value) = placeholder {
                    Call::Dummy(value)
                } else {
                    self.make_call(&signature).unwrap_or_else(|err| {
                        eprintln!("external {}!{}: {err}; returning defaults", signature.dll, signature.symbol);
                        Call::Dummy(default_value(signature.type_return))
                    })
                };
                External { call, signature }
            })
        }).collect();
        for external in std::mem::replace(&mut self.externals, restored).into_iter().flatten() {
            if let Call::Ipc(handle) = external.call {
                self.ipc_manager.free(handle);
            }
        }
    }

    fn should_dummy(&self, signature: &dll::ExternalSignature) -> Option<gml::Value> {
        let dll = &signature.dll;
        let sym = &signature.symbol;
        let dll = Path::new(dll).file_name().and_then(|oss| oss.to_str()).unwrap_or(dll);

        let mut dummy = None;
        if self.dummy_audio || self.mute || self.isolated {
            if dll.eq_ignore_ascii_case("sgaudio.dll") || dll.eq_ignore_ascii_case("sxms-3.dll") {
                dummy = Some(gml::Value::Real(0.into()));
            } else if dll.eq_ignore_ascii_case("caster.dll") {
                if sym == "caster_error_message" || sym == "caster_version" {
                    dummy = Some(gml::Value::Str("".into()));
                } else {
                    dummy = Some(gml::Value::Real(0.into()));
                }
            }
        }

        if dll.eq_ignore_ascii_case("gmeffect_0.1.dll") {
            // TODO: don't
            // ^ floogle's original comment, whatever it may mean
            // ^ viri's original comment, made without consulting floogle
            dummy = Some(gml::Value::Real(0.into()));
        }

        dummy
    }
}
