# Virtual Location for Linux

[English](README.md) | [简体中文](README.zh-CN.md)

**Linux 版的虚拟定位控制台，对应 [Sarab Desktop](https://github.com/Kreeli/sarab-desktop) 在 Windows 上的功能。** 在 Linux 上，这件事的技术路径完全不同：没有 GNSS 驱动可以替换，所以本项目从 **GeoClue 的 static 定位源** 这一层注入，用 `conf.d` 覆盖配置关掉 Wi-Fi、模组和 GeoIP 等真实来源，再重启服务。

不需要内核模块，不需要关闭 Secure Boot，**Wayland 下同样有效**。

## 为什么是这个方案

Windows 上 Sarab 替换的是定位驱动。Linux 桌面没有这一层：GNOME、Firefox、Chromium、Electron 应用全都通过 **GeoClue 2** 的 D-Bus 服务取位置。所以注入点只有一处是真正通用的 —— GeoClue 的数据源层。本项目用它自带的 `static-source`：

* `static-source` 从 `/etc/geolocation` 读四行（纬度、经度、海拔、精度），把它当作真实定位上报
* `/etc/geoclue/conf.d/90-vlocation.conf` 打开 static 源，关闭 `wifi`、`3g`、`cdma`、`modem-gps`、`network-nmea`、`compass`
* 重启 `geoclue.service` 让配置生效

这两条同时也是卸载时的还原点，`uninstall.sh` 会把安装前的内容放回去。

## 功能

* **概览** — 当前状态、目标坐标与系统实际读数并排显示；应用与核验是两个独立按钮
* **定位** — 经纬度/海拔/精度、度分秒、经纬度十进制、Google Maps 链接解析、地址搜索（OpenStreetMap 免 Key，或 Google 需自己的 Key）、点击地图选点
* **位置收藏** — 保存、载入、应用、移除并撤销、导入导出（最多 200 条）
* **操作记录** — 本地记录每次修改与核验结果，可清空
* **设置** — 简体中文 / 繁體中文 / 日本語 / English 即时切换、日间夜间跟随系统、四种强调色、界面缩放 90–125%
* **安装与修复** — 逐项检查 GeoClue 服务、守护进程、定位文件、覆盖配置、桌面定位总开关，并一键重写后端文件
* **托盘常驻** — 关闭窗口只隐藏到托盘（StatusNotifierItem），右键菜单里才有"退出"；可设开机自启

## 核验是真实读数，不是开关

这是本项目与大多数"改配置就算成功"的工具最重要的区别。`overview.verify` 会：

1. 通过 D-Bus 向 GeoClue 申请一个客户端（`RequestedAccuracyLevel = EXACT`）
2. 等待 `LocationUpdated` 信号，读回 `Latitude`/`Longitude`/`Accuracy`
3. 与目标坐标做 haversine 比对，按 "距离 ≤ max(50 m, 读数精度 + 目标精度)" 判定

配置写成功但还有真实源抢占时，这一步会明确报告"系统读数相差 X 米"，而不是给一个绿色对勾。

## 安装

需要 Ubuntu 22.04+ / Debian 12+ / Fedora 39+ 一类带 GeoClue 2 与 GTK 4 的发行版。

```bash
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-gdkpixbuf-2.0 python3-dbus
sudo ./install.sh
vlocation-for-linux
```

安装脚本会放入 GUI、特权守护进程、D-Bus 策略、polkit 动作与 systemd 单元，并启用 `vlocationd`。**安装本身不会修改任何定位**，只有你在界面里点"应用"时才会写入。

卸载：

```bash
sudo ./uninstall.sh                # 保留个人设置与收藏
sudo ./uninstall.sh --purge-user-data
```

## 架构

```
┌─────────────────────────┐   D-Bus (session-independent)   ┌──────────────────────┐
│ vlocation-for-linux     │ ──────────────────────────────► │ vlocationd (root)    │
│   GTK4 + libadwaita     │   Apply / Clear / Repair        │   polkit check       │
│   非特权，用户身份运行     │ ◄────────────────────────────── │   原子写 /etc/geolocation │
└─────────────────────────┘        JSON status            └──────────┬───────────┘
           │                                                          │
           │ 读回核验（普通 GeoClue 客户端）                             │ systemctl restart geoclue
           ▼                                                          ▼
┌──────────────────────────────────────────────────────────────────────────────┐
│ GeoClue 2  ── static-source (/etc/geolocation) + conf.d drop-in              │
└──────────────────────────────────────────────────────────────────────────────┘
```

* GUI 从不碰 `/etc`，所有特权操作走守护进程 + polkit 认证
* 守护进程用 `O_TMPFILE` 风格（临时文件 + `os.replace`）原子写入，任何时刻都不会出现半截文件 —— GeoClue 遇到格式错误的一行会**清空**定位，所以这一点必须保证
* 每次写入前备份原始文件，清单存在 `/var/lib/vlocation/manifest.json`

## 已知边界

* **公网 IP 不归它管。** 走 IP 定位的应用、以及用自身账户/网络数据的服务仍会看到你的真实位置。系统读回成功不等于覆盖了所有应用。
* **GNOME 位置总开关必须是开的。** 关着的时候 GeoClue 的 agent 上报 `max_accuracy = 0`，会拒绝所有客户端（`Geolocation disabled for UID 1000`）。安装与修复页会明确提示并给一个跳转按钮。
* 需要 GeoClue **2.7 及以上**（`conf.d` 覆盖配置与 `static-source` 的 `scramble-location` 行为都在这个版本线）。更老的版本需要改主配置，脚本会检测并在修复页报出来。
* Wayland 下无需额外处理，因为这个方案根本不涉及输入或窗口系统。

## 开发

```bash
python3 tests/test_all.py          # 38 个离线测试，不需要 root、不需要显示器
python3 -m vlocation.app --self-test
python3 -m vlocation.daemon.vlocationd --selftest
```

用沙箱根目录测试特权路径（不会碰真实 `/etc`）：

```bash
VLOCATION_ROOT=/tmp/vlroot python3 -m vlocation.daemon.vlocationd --print-status
```

`VLOCATION_ROOT` 会把所有系统路径加上前缀，并跳过 `systemctl` 与 polkit —— 它是测试夹具，正常安装时不存在。

验证过的环境：Ubuntu 26.04 / GNOME / Wayland / GTK 4.22 / libadwaita 1.9.1 / GeoClue 2.7.2。

## 许可

MIT，© 2026 Kreeli。设计参照 [Sarab Desktop](https://github.com/Kreeli/sarab-desktop)（MIT），定位核心概念来自 [TheMRVX/Sarab](https://github.com/TheMRVX/sarab)。本仓库**不包含**上游 Windows 驱动或 Rust CLI 的任何代码 —— Linux 侧的注入机制是独立的，没有可复用之处。
