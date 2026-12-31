# 耐宠 Europa Pro 在 HA 官方 Tuya 中的只读验证

在隔离的 HA Core 2026.10.4 中，补齐型号映射和平台实体定义后，官方 Tuya 可以从模拟上报创建并更新 **8 个只读实体**。只装型号映射时，HA 仍然显示 0 个实体。这里的代码用于复现实验，常规用户请使用 [v0.2.0 社区集成](https://github.com/bigheadsnake/ha-furdear-europa-pro/releases/tag/v0.2.0)。

## 哪些数据来自真机

- 测试 HA 中的官方 Tuya 诊断显示设备在线，品类为 `cwwsq`，消息连接已建立，`support_local` 为真。未匹配型号适配，`status`、`status_range`、`function` 和 `local_strategy` 均为空。
- 在涂鸦开发者平台只读查询了[物模型](https://developer.tuya.com/cn/docs/cloud/bd68171262?id=Kcp4utbhzzfgo)和设备影子。两份结果中有 43 个属性的编号、代码和数据类型一致。影子保存上次上报的值，不能据此推断实时性。
- 另取以下 8 个属性的值，在临时进程里转成 SDK 的数字编号消息回放。8 个实体均与预期一致。仓库中的复现脚本只使用合成数据，不含家庭设备 ID、账号、影子报文或实际计划。
- 仍需观察官方 Tuya 账号是否收到相同的 MQTT 消息，以及重连后的首次同步。实验没有连接喂食器、控制硬件、修改常驻 HA，或向官方仓库提交变更。

## 八个只读实体

| DP | 涂鸦字段 | 物模型类型及权限 | 在 HA 中的含义 |
| ---: | --- | --- | --- |
| 155 | `manu_feed` | 布尔，读写 | 电子旋转盖，沿用社区集成的解释 |
| 164 | `manu_hot` | 布尔，读写 | 手动加热开关，不能据此判断自动预热是否正在运行 |
| 170 | `palte_num` | 整数 1–5，只读 | 食盘序号 |
| 172 | `feed_mode` | 枚举，读写 | 喂食模式，`0` 手动，`1` 智能 |
| 173 | `manu_cool` | 布尔，读写 | 冷藏开关，无法反映实际温度 |
| 174 | `feed_status` | 布尔，只读 | 设备报告的喂食状态，无法证明猫实际进食 |
| 184 | `cur_palte_num` | 枚举 1–5，只读 | 当前出口盘 |
| 185 | `ctrl_rotate_plate_num` | 枚举 1–5，读写 | 目标盘，不代表已经到位 |

保留物模型原有的 `palte` 拼写。4 个布尔值对应 `binary_sensor`，其余对应 `sensor`。枚举按原始字符串显示。即使物模型允许写入，实验映射也只声明读权限。DP 203 的 `manual_feed` 是数值，和 DP 155 的布尔字段分开处理。

## 如何复现

使用装有 HA Core 2026.10.4、tuya-device-handlers 0.0.31 和 tuya-device-sharing-sdk 0.2.15 的一次性测试容器。在本目录执行以下命令，确保容器内的回环端口 18129 空闲。

```sh
python -B tuya_replay.py
```

每组启动独立进程和临时配置目录。脚本替换账号初始化和消息订阅，直接向 SDK 的上报处理函数传入模拟消息。实体注册与状态更新由 HA 完成。无需登录或提供密钥。不要将脚本导入运行中的 HA 进程。

| 测试条件 | SDK 映射数 | HA 实体数 |
| --- | ---: | ---: |
| 原始空字段 | 0 | 0 |
| 只加载 `quirk.py` | 8 | 0 |
| 只加载 `platforms.py` | 0 | 0 |
| 同时加载两项 | 8 | 8 |

- [quirk.py](quirk.py) 只对指定型号注册映射。[platforms.py](platforms.py) 在当前进程中临时扩展两个平台，并按型号过滤新增字段。退出后还原。单独复制其中一个文件不能启用这些实体。
- [tuya_replay.py](tuya_replay.py) 检查首报前为 `unknown`、完整上报、局部更新、目标盘与出口盘暂时不同、另一型号上同名字段的隔离、DP 203 与 155 的区分及零控制命令。
- 此处依赖特定版本的内部接口。向上游移植时应使用其当前的平台定义、翻译和测试机制，避免把实验中的运行时替换带进正式集成。

## 原生接入还差什么

1. 在隔离 HA 中被动观察真实消息。核对首次上报、增量状态和重连，尤其要区分开关、硬件运行和喂食完成。没有收到上报时保持未知。
2. 按 [tuya-device-handlers 的适配指南](https://github.com/home-assistant-libs/tuya-device-handlers#writing-a-quirk) 整理型号映射和回归测试。在 [HA Core 的 Tuya 集成](https://github.com/home-assistant/core/tree/dev/homeassistant/components/tuya) 中补充受型号约束的实体定义及翻译。
3. DP 223 的 `meal_plan` 在影子中有数据。[社区解码器](../../custom_components/furdear_europa/meal_plan.py) 每条读取 9 字节，包含盘号、用餐窗口和加热设置。[官方计划服务](https://github.com/home-assistant/core/blob/dev/homeassistant/components/tuya/services.py) 使用份数表示喂食量。盘号不能当作份数，实验没有注册计划写入服务。摄像头和控制功能也不在本次验证范围内。
