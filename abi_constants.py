# Minimal ABIs for onchain.py: only the view functions we call and their type dependencies.

POOL_ABI: list = []

PRAGMA_ORACLE_ABI: list = [
    {"type": "impl", "name": "IOracleImpl", "interface_name": "pragma::oracle::oracle::IOracleABI"},
    {"type": "enum", "name": "pragma::entry::structs::DataType", "variants": [{"name": "SpotEntry", "type": "core::felt252"}, {"name": "FutureEntry", "type": "(core::felt252, core::integer::u64)"}, {"name": "GenericEntry", "type": "core::felt252"}]},
    {"type": "enum", "name": "core::option::Option::<core::integer::u64>", "variants": [{"name": "Some", "type": "core::integer::u64"}, {"name": "None", "type": "()"}]},
    {"type": "struct", "name": "pragma::entry::structs::PragmaPricesResponse", "members": [{"name": "price", "type": "core::integer::u128"}, {"name": "decimals", "type": "core::integer::u32"}, {"name": "last_updated_timestamp", "type": "core::integer::u64"}, {"name": "num_sources_aggregated", "type": "core::integer::u32"}, {"name": "expiration_timestamp", "type": "core::option::Option::<core::integer::u64>"}]},
    {"type": "enum", "name": "pragma::entry::structs::AggregationMode", "variants": [{"name": "Median", "type": "()"}, {"name": "Mean", "type": "()"}, {"name": "ConversionRate", "type": "()"}, {"name": "Error", "type": "()"}]},
    {"type": "interface", "name": "pragma::oracle::oracle::IOracleABI", "items": [{"type": "function", "name": "get_data", "inputs": [{"name": "data_type", "type": "pragma::entry::structs::DataType"}, {"name": "aggregation_mode", "type": "pragma::entry::structs::AggregationMode"}], "outputs": [{"type": "pragma::entry::structs::PragmaPricesResponse"}], "state_mutability": "view"}]},
]

LST_MINTING_CURVE_ABI: list = [
    {"type": "impl", "name": "_Identity", "interface_name": "starkware_utils::interfaces::identity::Identity"},
    {"type": "impl", "name": "MintingImpl", "interface_name": "staking::minting_curve::interface::IMintingCurve"},
    {"type": "interface", "name": "staking::minting_curve::interface::IMintingCurve", "items": [{"type": "function", "name": "yearly_mint", "inputs": [], "outputs": [{"type": "core::integer::u128"}], "state_mutability": "view"}]},
]

LST_STAKING_ABI: list = [
    {"type": "impl", "name": "_Identity", "interface_name": "starkware_utils::interfaces::identity::Identity"},
    {"type": "impl", "name": "StakingImpl", "interface_name": "staking::staking::interface::IStaking"},
    {"type": "struct", "name": "staking::staking::objects::NormalizedAmount", "members": [{"name": "amount_18_decimals", "type": "core::integer::u128"}]},
    {"type": "interface", "name": "staking::staking::interface::IStaking", "items": [{"type": "function", "name": "get_current_total_staking_power", "inputs": [], "outputs": [{"type": "(staking::staking::objects::NormalizedAmount, staking::staking::objects::NormalizedAmount)"}], "state_mutability": "view"}]},
]

LST_REWARD_SUPPLIER_ABI: list = [
    {"type": "impl", "name": "_Identity", "interface_name": "starkware_utils::interfaces::identity::Identity"},
    {"type": "impl", "name": "RewardSupplierImpl", "interface_name": "staking::reward_supplier::interface::IRewardSupplier"},
    {"type": "interface", "name": "staking::reward_supplier::interface::IRewardSupplier", "items": [{"type": "function", "name": "get_alpha", "inputs": [], "outputs": [{"type": "core::integer::u128"}], "state_mutability": "view"}]},
]
