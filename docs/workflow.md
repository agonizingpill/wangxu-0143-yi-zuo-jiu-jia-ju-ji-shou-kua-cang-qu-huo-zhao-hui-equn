# 业务操作路径

石湾旧物合作社从三个转运仓取货。客服接到自提请求时合并材质类别及车门适配候选，再核对寄售权限、装运人员和当日仓口余量。

| 接续来源 | 操作 | 可核验结果 |
|---|---|---|
| 上游登记 | `consignment-depot` | `{"vehicle_class": "van", "depot_name": "石湾仓"}` |
| depots | `consign-agreement` | `{"agreement_state": "listed", "venue": "石湾仓"}` |
| agreements | `furniture-lot` | `{"transfer_width": 58, "label": "oak desk"}` |
| depots | `pickup-slot` | `{"window_size": 240, "booking_kind": "staffed"}` |
| lots、calendar_slots | `lift-check` | `{"handling": "pair", "in_door": 1}` |

先执行 `python3 -m app demo`。示例会在临时数据库内重放当前结果、传入脏输入、撤回源记录、重新读取下游结果。`fixtures/desk.json` 可作为真实输入格式示例。


`reserve-furniture-collection` 携带 `handoff`、`day`、`buyer`、`vehicle_width_cm` 与所见 `lot_revision`。一次只能为一个取货人预留。`verify-furniture-permit` 按 `permit` 重验。发现禁止寄售时由管理员提交 `block-furniture-sale` 的 `lot` 和 `notice`。

## 照原数补登与复尺

`furniture-lot` 携带与当前版本完全相同的业务字段重登时不开新版本（即使 `source` 不同），下游取货证不会因 `lot_revision` 失配而失效。只有尺寸、价格、分类、材质或寄售协议确实变化才产生新版本。复尺改尺寸后，需用新的 `expected_revision` 重新提交对应 `lift-check`，把工位挂到新 lot 版本上；原取货证仍然有效，`verify-furniture-permit` 按工位当前链路重验，不再因版本递增误判 `source_revised`。

## 接驳车派位

复尺后宽于自提车门的桌子，由操作员提交 `shuttle-transfer`，字段为 `permit`、`day`（缺省取当天）与可选 `door_width_cm`（缺省 90 厘米，即合作社接驳车车门）。接驳车每天只跑一趟、只装一张桌：

- 桌子宽于接驳车门时直接落为 `stored`（留仓待运），不占用当天车次；
- 当天车次尚未占用且桌子放得下时落为 `shuttle`，先到先得；
- 车次已被占用后，后来的申请落为 `stored`。

同一取货证的重复申请回放既有派位，数据库唯一索引保证并发提交也只会落一张 `shuttle`。`inspect-shuttle-transfer` 按 `permit` 查派位，`list-shuttle-transfer` 分页列出全部派位。`verify-furniture-permit` 对已派位的证返回 `outcome`（`shuttle` 或 `stored`）、实际 `door_width` 与 `handoff`（`shuttle` 或 `warehouse`），凭原证查到的去向与派车记录一致。
