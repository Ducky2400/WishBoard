# A 类必答字段表

> 单一来源：`wishboard/spec.py` 中的 `A_FIELDS`（本文件为其可读摘要，字段增改以代码为准并同步本表）。

规则：**不设题数上限，设充分性门**——影响电路正确、可制造、结构兼容、成本的未知项必须问到明确；不影响结果的不问。所有必答项解决且无阻塞冲突，才允许进入生成。

| 字段 | 标题 | 类型 | 为什么问 | 选项（★ 为推荐默认） |
|---|---|---|---|---|
| `power.input` | 供电方式 | 单选 | 决定输入保护、充电与稳压链路 | ★ `usb_c_5v`、`li_ion_battery`、`dc_12v`、`other` |
| `power.load_current_ma` | 最大负载电流 | 单选 | 决定 LDO 还是 Buck、走线与连接器 | ★ `under_300`、`300_1000`、`1000_2000`、`above_2000` |
| `mcu` | 主控方案 | 单选 | 决定核心、调试接口、引脚预算 | ★ `esp32_c3_mini`、`esp32_s3`、`stm32f103`、`none`、`other` |
| `peripherals` | 功能外设 | 多选 | 决定积木拼装、总线与引脚分配 | ★ `sht3x_temp_humidity`、`oled_i2c`、★ `buttons_led`、`buzzer`、`ws2812_rgb`、`light_sensor`、`gpio_header`、`other` |
| `interfaces` | 对外接口与调试 | 多选 | 决定连接器、保护与板边布局 | ★ `usb_power`、★ `uart_debug`、`swd_header`、`i2c_header`、`gpio_header`、`none` |
| `mechanical.size_max_mm` | 外形尺寸上限 | 文本 | 决定放不放得下、是否干涉 | 例如 `40x30` |
| `mechanical.mounting` | 安装方式 | 单选 | 决定安装孔数量与位置 | ★ `2x_m2.5`、`4x_m2.5`、`4x_m3`、`no_holes` |
| `mechanical.enclosure` | 外壳条件 | 单选 | 影响接口朝向、净空与限高 | ★ `open_board`、`standard_box`、`custom_enclosure` |
| `budget_cny` | 单板 BOM 成本上限 | 单选 | 决定器件档位与贴片方式 | `under_20`、★ `20_50`、`50_100`、`100_plus` |
| `environment` | 使用环境 | 单选 | 决定防护、ESD、温湿度范围 | ★ `indoor`、`portable`、`outdoor`、`industrial` |

## 冲突规则（阻塞生成）

| 编号 | 规则 | 修复建议 |
|---|---|---|
| C1 | USB-C 5V 供电 + 负载 2A 以上 | 改 12V 输入 + Buck，或大电流负载放外置驱动模块 |
| C2 | 锂电池供电但接口里没有 USB-C 充电口 | 增加 USB Type-C 充电口，或补充其他充电方式 |

## 用法

```bash
wishboard spec init "做个提醒我浇花的装置" -o spec.json   # 新建
wishboard spec card spec.json                             # 查看决策卡（全部缺失的 A 类项）
wishboard spec answer spec.json '{"mcu":"esp32_c3_mini"}' # 写入用户答案
wishboard spec defaults spec.json                         # 缺失项采用推荐默认值（source=default）
wishboard spec check spec.json                            # 充分性 / 冲突 / 枚举校验
```