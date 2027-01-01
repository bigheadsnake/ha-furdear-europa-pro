# 审阅与验证

[使用说明](../README.md) · [实体和点位](entities.md)

## 建议审阅顺序

| 文件 | 重点 |
| --- | --- |
| [manifest.json](../custom_components/furdear_europa/manifest.json) 和 [config_flow.py](../custom_components/furdear_europa/config_flow.py) | 确认依赖、单台确认、多台选择、手动地址和重复配置处理 |
| [discovery.py](../custom_components/furdear_europa/discovery.py) | 核对账号设备去重、DHCP 匹配、UDP 地址查找和重新加载通知 |
| [__init__.py](../custom_components/furdear_europa/__init__.py) | 核对本地连接、写入前置条件、状态包过滤、重新发现与存储。旧设备缺失密钥时应提示重新认证 |
| [meal_plan.py](../custom_components/furdear_europa/meal_plan.py) 与 [sensor.py](../custom_components/furdear_europa/sensor.py) | 第六字节决定计划预热标志。保留未知时长和原始重复掩码，区分缓存和新上报 |
| [camera.py](../custom_components/furdear_europa/camera.py) | 临时源续期、HLS 截图超时、RTSP 回退、方向校正。视频地址不应进入日志或仓库 |
| [entity.py](../custom_components/furdear_europa/entity.py) 及各平台模块 | 设备归属、ID 后缀、点位缺失时的可用性、方向和枚举映射 |
| [account.py](../custom_components/furdear_europa/account.py) | 检查独立登录、账户过滤、令牌刷新与视频请求，禁止访问其他集成的配置或客户端 |

## 无设备单元测试

在项目根目录运行，仅需要 Python 标准库。

```sh
python -B -m unittest discover -s tests -v
```

覆盖清单、文档链接、产品标识检查、双语字段、图标、多条计划、禁用标志、损坏或截断的报文、范围错误和未知预热时长。输入是合成数据。

## 隔离的 Home Assistant 测试

[ha_smoke.py](../tests/ha_smoke.py) 在临时配置目录创建 HA 实例。它使用 HA 的配置流程和 DHCP 匹配器，模拟 Tuya 账号、UDP 广播和 LAN 连接，使用保留的文档示例地址。测试不需要真实账号、配置目录或摄像头。

可在装有 HA Core 2026.10.4、TinyTuya 1.21.1 和相应依赖的独立环境执行 `python tests/ha_smoke.py`，不要运行在生产配置目录里。下面的容器示例适用于 POSIX shell，需事先准备好 HA 镜像和匹配的 TinyTuya wheel。挂载项目和 wheel 时均为只读，不挂载运行中的 HA 数据。

```sh
network=$(docker network create --internal "furdear-test-$$")
trap 'docker network rm "$network"' EXIT
docker run --rm --network "$network" --workdir /tmp \
  -v "$PWD:/src:ro" -v "$WHEELS:/wheels:ro" \
  --entrypoint sh ghcr.io/home-assistant/home-assistant:2026.10.4 \
  -c 'uv pip install --offline --no-deps --python "$(command -v python)" /wheels/tinytuya-1.21.1-*.whl && python -B /src/tests/ha_smoke.py && python -B /src/tests/startup_cases.py'
```

[重启测试](../tests/startup_cases.py) 使用同一临时配置目录启动两个独立 HA 进程。使用模拟扫码、过期重试和独立账户，验证令牌更新、重新启动、账户身份校验、视频请求、手动配对和旧版重新认证。两个进程均未配置官方 Tuya。

运行前将 `WHEELS` 指向包含该 wheel 的目录。脚本使用 Python 断言，请勿启用 `-O`。

| 检查 | 预期结果 |
| --- | --- |
| 配置表单、设备和实体注册 | 非法地址被拒绝，一个设备下有 25 个预期 ID，初次加载无控制写入 |
| 自动发现与多台配对 | [发现测试](../tests/discovery_cases.py) 覆盖 DHCP 事件、扫码账户晚加载、同名设备、共享设备、重复确认和手填兜底 |
| 两台喂食器 | 共 50 个实体，两个设备 ID 和两份计划缓存。第二台的制冷指令不会发送给第一台 |
| 错误地址 | 不保存错误设备的状态，不允许复用被占用的 IP。未确认前没有建立控制连接 |
| 智能模式、转盘移动、电子盖打开 | 非法操作均被拦截，没有发出相应写入 |
| 合法动作 | 模拟制冷、模式、选盘、开关电子盖、开关手动加热按顺序写入 |
| 摄像头 | 左转服务发送方向和停止，模拟 HLS 超时后选择 RTSP |
| 直播重连 | 模拟旧流重试，先结束旧任务，再更新地址。健康的流在复用期内不重复申请 |
| 地址变化 | 不接受错误应答，完整应答后才保存新地址 |
| 计划 | 收到不支持的格式时保留上次可解析计划，重载后可从缓存恢复 |
| 卸载 | 正常卸载配置项，移除时清理缓存 |

## 实机对照范围

隔离测试验证实体注册和程序分支。它无法证明特定固件是否支持云视频、实际解码分辨率、机械动作、全部录像模式或断电后的网络表现。后续可在同一时间对照 App、官方 Tuya 和本地实体的只读状态，先核对制冷和模式，再核对计划标志与同步时间。请勿让两套自动化同时向同一台设备发指令。

同名多机测试使用两台模拟设备，尚未在真实双机网络验证 DHCP 指纹及广播到达率。计划删除的空报文、中国以外地区的云端接口和正式 HACS 收录尚未验证。

## 云端和发布检查

- [云端查询](../custom_components/furdear_europa/cloud.py) 使用单独的开发者项目密钥。[模拟响应测试](../tests/cloud_cases.py) 仅使用虚构的凭据和计划，不需要真实设备。
- 在涂鸦 API 调试台验证了定向影子查询与 v2.1 上报日志。HA 测试覆盖模拟的鉴权、响应筛选、无报告、超时、凭据错误、不可识别的内容、旧记录保护和关闭云端后的重载。三个 GET 请求的签名已使用合成样本对照 TinyTuya 验证。仍未使用真实开发者密钥从 HA 端发起请求。
- 本地实例只监听回环端口 18129。模拟设备与所有测试存储随临时目录销毁。
- [GitHub Actions](../.github/workflows/validate.yml) 执行包检查、Hassfest、HACS 校验和禁网 HA 安装测试。首次提交后要检查所有任务结果，尤其是 GitHub 的仓库描述、主题和 Issues 设置。此工作流没有发布步骤。
- [MIT 许可证](../LICENSE) 覆盖本仓库代码。请勿提交 `.storage`、访问令牌、真实设备编号、局域网密钥、调试台请求或摄像头影像。

## 0.3.0 独立授权验证

- 账户与设备使用本集成下的不同配置条目。扫码调用涂鸦设备共享 SDK 的 Home Assistant 授权接口，使用公开客户端标识及授权类型。每次登录均需用户独立确认。本集成自行管理终端、令牌刷新和视频请求，不导入 HA 的 Tuya 组件，也不查阅其账户条目或设备列表。
- 隔离 HA 测试使用模拟账号验证登录重试、令牌持久化、拒绝更换账户、视频鉴权失败后重新扫码、旧条目补充密钥、手动授权、退出账户和本地控制隔离。
- 真实扫码在独立 HA 上完成。测试用的模拟喂食器通过耐宠账户识别出目标设备并确认密钥可用字段存在。该账户成功请求直播地址，测试端完成 JPEG 截图解码。未保存视频地址或截图。真实喂食器的第二个局域网连接保持停用，控制、地址恢复和多台隔离均用模拟器验证。
