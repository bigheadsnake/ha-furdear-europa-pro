# 实体和数据点

[返回说明](../README.md)

表中的 DP 是设备在 Tuya LAN 上报告的编号。ID 采用未重命名的全新 HA 2026.10.4 实例的测试结果。每行表示一个实体。同一 DP 可同时提供开关和只读状态。

## 喂食与温控

| 实体 ID | DP | 功能 | 读写 |
| --- | --- | --- | --- |
| `select.furdear_europa_pro_feeding_mode` | 172 | 手动 `"0"`、智能 `"1"` | 读写 |
| `select.furdear_europa_pro_target_tray` | 185 | 请求切到 1–5 号盘，字符串 | 读写 |
| `sensor.furdear_europa_pro_current_tray` | 170 | 到位盘号，整数 | 只读 |
| `binary_sensor.furdear_europa_pro_tray_moving` | 170、185 | 当前盘与目标盘不相等时为开，无法直接测量电机动作 | 推导 |
| `switch.furdear_europa_pro_feeding_lid` | 155 | 电子旋转盖，打开为真 | 读写 |
| `binary_sensor.furdear_europa_pro_lid_open` | 155 | 同一盖状态，供只读展示和触发器使用 | 只读 |
| `switch.furdear_europa_pro_cooling` | 173 | 制冷开关，两种模式均可操作 | 读写 |
| `switch.furdear_europa_pro_heating` | 164 | 手动加热，缺少该点时显示不可用 | 读写 |
| `sensor.furdear_europa_pro_meal_plan` | 223 | 最近一组计划及接收时间 | 只读 |

## 摄像头与存储

| 实体 ID | DP 或来源 | 功能 | 读写 |
| --- | --- | --- | --- |
| `camera.furdear_europa_pro_live` | Tuya 云 | 直播和即时截图 | 只读 |
| `button.furdear_europa_pro_camera_left` | 119、116 | 向左 `"6"`，约 0.55 秒后发送停止 | 动作 |
| `button.furdear_europa_pro_camera_right` | 119、116 | 向右 `"2"`，约 0.55 秒后发送停止 | 动作 |
| `number.furdear_europa_pro_camera_volume` | 240 | 扬声器音量，0–100，步长 1 | 读写 |
| `switch.furdear_europa_pro_camera_flip` | 103 | 设备画面翻转 | 读写 |
| `switch.furdear_europa_pro_camera_watermark` | 104 | 时间水印 | 读写 |
| `switch.furdear_europa_pro_camera_privacy` | 105 | 隐私模式，开启时方向按钮不可用 | 读写 |
| `select.furdear_europa_pro_night_vision` | 108 | 自动、关闭、开启 | 读写 |
| `switch.furdear_europa_pro_motion_detection` | 134 | 移动侦测 | 读写 |
| `select.furdear_europa_pro_motion_sensitivity` | 106 | 低、中、高 | 读写 |
| `switch.furdear_europa_pro_sd_recording` | 150 | SD 卡录像设置，开启并不保证有卡或正在录制 | 读写 |
| `select.furdear_europa_pro_record_mode` | 151 | 事件录像、连续录像 | 读写 |
| `sensor.furdear_europa_pro_sd_status` | 110 | 正常、异常、空间不足、格式化中、无存储卡、未知 | 只读 |

直播通过官方 Tuya 运行时申请短期播放源，重新创建流时可在 30 秒后更新源。未指定尺寸的截图优先尝试 HLS，并尝试排除过暗的开场帧。失败或超时再申请 RTSP 源。手动指定尺寸时直接使用 RTSP 路径。实际分辨率由上游决定。

## DP 223 记录结构

Base64 解码后每条计划占 9 字节，允许连续多条记录。下标从 0 开始。仅接收非空且整包可解析的数据，不用部分解析结果覆盖历史快照。

| 偏移 | 属性 | 本版解释 |
| --- | --- | --- |
| 0 | `repeat_mask` | 0–127，仅将 127 解读为每天 |
| 1、2 | `time` | 小时与分钟，按 24 小时制显示 |
| 3 | `tray` | 1–5 |
| 4 | `window_minutes` | 当前解析器接受 15–240 分钟 |
| 5 | `heating_enabled` | 上报标志 0 或 1，不推断实际加热状态 |
| 6 | `heating_minutes` | 0x0A 对应 15，0x19 对应 30，其他编码保留为空 |
| 7 | `enabled` | 计划是否启用 |
| 8 | 未暴露 | 含义未确认 |

若 App 与计划标志不一致，记录固件和操作顺序，分别核对修改前后报告、同步时间与实际动作。不要根据盘号或时钟覆盖预热标志。

## 本地连接

协调器每 2 秒请求一次完整状态，读写共用锁。状态必须含 DP 155、170、172、173、185 且为查询应答。期间收到的推送用于捕捉计划。模式变更后重新建立连接读回，无法确认就报告错误。其他写入后刷新，设备动作可能尚未完成。

状态读取失败时，最多监听约 8 秒广播，随后至少间隔 30 秒再尝试发现。仅对相同设备 ID 的新地址发起连接，校验通过后才替换缓存地址。DP 156 的物理含义、剩余粮重和食物温度未可靠确认，未作为实体提供。
