# Windows 客户端本机播放

在“播放控制”标题旁的“播放方式”选择“本机播放”，搜索三平台音乐并添加，或从“我的曲库”导入歌单/收藏夹。音频通过这台电脑的 Windows 输出设备播放，无需 Bot Token、服务器或语音频道。音乐平台登录和歌曲权限继续适用。

右侧提供输出设备、音量和静音；底部提供暂停/继续、下一首、停止、进度跳转、单曲和列表循环。循环模式互斥，手动下一首可以离开正在单曲循环的歌曲。停止将当前歌曲回到起点，点击播放可重新开始；清空队列只移除待播歌曲。更换输出设备按已播放位置重新建流。

本机和 KOOK 使用独立队列，切换视图不停止另一端的播放。当前音量和队列保存在 Service 内存中，完整重启或退出时清空；初始音量为 50%。本机音频不经 Cloud 或 KOOK 转发。首轮支持三平台在线音乐的本机输出，本地文件管理和 Cloud 遥控本机音频不在此版本中。

## 音频链路

```mermaid
flowchart LR
  UI[桌面工作台\n本机队列与音量] --> IPC[受限 Python 桥接]
  IPC --> Service[Windows Edge Service\n独立本机播放器]
  Service --> Adapter[既有三平台适配器\n按需解析歌曲]
  Adapter --> Decoder[内置 FFmpeg\n48kHz 双声道 PCM]
  Decoder --> Gain[独立软件音量与静音]
  Gain --> Device[Windows 输出设备]
  Service -. 独立状态 .-> KOOK[既有 KOOK 队列与 RTP 输出]
```

`edge/local_playback.py` 在独立工作线程按需解析和播放，复用既有平台登录态。FFmpeg 以无控制台、参数数组方式运行，PCM 缓冲有固定上限；暂停保留设备位置，跳转、更换设备和停止只回收该次解码器。Guardian 的 Windows Job Object 在应用退出时回收自有进程。

`edge/audio_output.py` 封装 Windows WinMM 输出，进度采样来自设备实际播放位置。软件增益仅作用于本机播放器的 PCM，不修改 Windows 或其他程序的音量。输出层独立封装，后续可替换为 WASAPI；接口依据 [Microsoft Waveform Audio](https://learn.microsoft.com/en-us/windows/win32/multimedia/waveform-audio-reference) 和 [播放位置说明](https://learn.microsoft.com/en-us/windows/win32/multimedia/retrieving-the-current-playback-position)。

## 接口与隔离

Service 仅在 `WINDOWS_EDGE_LOCAL_OPEN` 模式注册 `GET /api/local/playback`、`GET /api/local/devices` 及固定操作的 `POST /api/local/playback/{action}`。现有回环地址、Host 和 Origin 检查继续生效。桌面桥接使用固定 `local.*` 操作名，这些操作没有加入 Cloud Relay 动作表。

界面只提交平台歌曲 ID 和歌单 ID，不接受媒体 URL、本地路径或 FFmpeg 参数。解析后的音频地址留在 Service，状态接口只返回歌曲信息和播放状态；错误及日志不输出签名 URL。界面切换输出时丢弃旧请求，防止频道的延迟响应覆盖本机队列。
