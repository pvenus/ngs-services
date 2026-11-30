from pathlib import Path
import importlib.util
_contract_path=Path(__file__).resolve().parents[2]/'contracts'/'worker_registry.py'
_contract_spec=importlib.util.spec_from_file_location('ngs_worker_registry_contract',_contract_path)
_contract=importlib.util.module_from_spec(_contract_spec)
_contract_spec.loader.exec_module(_contract)
validate_registry=_contract.validate_registry
validate_active_registry=_contract.validate_active_registry

_admission_spec=importlib.util.spec_from_file_location('ngs_workflow_admission',_contract_path.with_name('workflow_admission.py'))
_admission=importlib.util.module_from_spec(_admission_spec)
_admission_spec.loader.exec_module(_admission)
valid_portrait_direction_repair=_admission.valid_portrait_direction_repair
