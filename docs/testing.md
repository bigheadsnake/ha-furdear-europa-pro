# 审阅与验证

[使用说明](../README.md) · [实体和点位](entities.md)

## 建议审阅顺序

| 文件 | 重点 |
| --- | --- |
| [manifest.json](../custom_components/furdear_europa/manifest.json) 和 [config_flow.py](../custom_components/furdear_europa/config_flow.py) | 确认依赖、产品筛选、单设备限制、IPv4 输入和重复配置处理 |
| [__init__.py](../custom_components/furdear_europa/__init__.py) | 核对本地连接、写入前置条件、状态包过滤、重新发现与存储。官方 Tuya 的 runtime_data 接口可能随 HA 版本变化 |
| [meal_plan.py](../custom_components/furdear_europa/meal_plan.py) 与 [sensor.py](../custom_components/furdear_europa/sensor.py) | 第六字节决定计划预热标志。保留未知时长和原始重复掩码，区分缓存和新上报 |
| [camera.py](../custom_components/furdear_europa/camera.py) | 临时源续期、HLS 截图超时、RTSP 回退、方向校正。视频地址不应进入日志或仓库 |
| [entity.py](../custom_components/furdear_europa/entity.py) 及各平台模块 | 设备归属、ID 后缀、点位缺失时的可用性、方向和枚举映射 |

## 无设备单元测试

在项目根目录运行，仅需要 Python 标准库。

```sh
python -B -m unittest discover -s tests -v
```

覆盖多条计划、禁用标志、损坏或截断的报文、范围错误和未知预热时长。输入是合成数据。

## 隔离的 Home Assistant 测试

[ha_smoke.py](../tests/ha_smoke.py) 在临时配置目录创建 HA 实例。它替换设备查找和 LAN 连接，使用保留的文档示例地址。测试不需要真实账号、配置目录或摄像头。

可在装有 HA Core 2026.10.4、TinyTuya 1.21.1 和相应依赖的独立环境执行 `python tests/ha_smoke.py`，不要运行在生产配置目录里。下面的容器示例适用于 POSIX shell，需事先准备好 HA 镜像和匹配的 TinyTuya wheel。挂载项目和 wheel 时均为只读，不挂载运行中的 HA 数据。

```sh
docker run --rm --network none \
  -v "$PWD:/src:ro" -v "$WHEELS:/wheels:ro" \
  --entrypoint sh ghcr.io/home-assistant/home-assistant:2026.10.4 \
  -c 'uv pip install --offline --no-deps --python "$(command -v python)" /wheels/tinytuya-1.21.1-*.whl && python /src/tests/ha_smoke.py'
```

运行前将 `WHEELS` 指向包含该 wheel 的目录。脚本使用 Python 断言，请勿启用 `-O`。

| 检查 | 预期结果 |
| --- | --- |
| 配置表单、设备和实体注册 | 非法地址被拒绝，一个设备下有 22 个预期 ID，初次加载无控制写入 |
| 智能模式、转盘移动、电子盖打开 | 非法操作均被拦截，没有发出相应写入 |
| 合法动作 | 模拟制冷、模式、选盘、开关电子盖、开关手动加热按顺序写入 |
| 摄像头 | 左转服务发送方向和停止，模拟 HLS 超时后选择 RTSP |
| 直播重连 | 模拟旧流重试，先结束旧任务，再更新地址。健康的流在复用期内不重复申请 |
| 地址变化 | 不接受错误应答，完整应答后才保存新地址 |
| 计划 | 收到不支持的格式时保留上次可解析计划，重载后可从缓存恢复 |
| 卸载 | 正常卸载配置项 |

## 实机对照范围

隔离测试验证实体注册和程序分支。它无法证明特定固件是否支持云视频、实际解码分辨率、机械动作、全部录像模式或断电后的网络表现。后续可在同一时间对照 App、官方 Tuya 和本地实体的只读状态，先核对制冷和模式，再核对计划标志与同步时间。请勿让两套自动化同时向同一台设备发指令。

当前版本尚无多台同款选择器、完整英文实体翻译、计划删除报文确认或官方发布验证。未选择开源许可证，公开发布前应由仓库所有者确定授权条款。
