"""Four-language UI catalogue.

Sarab Desktop speaks zh-CN, zh-TW, ja-JP and en-US, and so does this port. The
keys are stable identifiers; the catalogues are plain dicts so a missing string
degrades to the English text (or the key) instead of crashing a page.

``{name}`` placeholders use :meth:`str.format`, so a translation may reorder
them freely.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Callable, Optional

log = logging.getLogger(__name__)

LANGUAGES = ("zh-CN", "zh-TW", "ja-JP", "en-US")

LANGUAGE_LABELS = {
    "auto": "auto",
    "zh-CN": "简体中文",
    "zh-TW": "繁體中文",
    "ja-JP": "日本語",
    "en-US": "English",
}

# --------------------------------------------------------------------------
# English is the reference catalogue; every other language is a full override.
# --------------------------------------------------------------------------

EN: dict[str, str] = {
    # Window / navigation
    "app.title": "Virtual Location",
    "app.subtitle": "GeoClue location control",
    "nav.location": "Location",
    "nav.favourites": "Favourites",
    "nav.logs": "Operation log",
    "nav.settings": "Settings",
    "nav.setup": "Setup & repair",
    "nav.overview": "Overview",
    "nav.section.location": "Location",
    "nav.section.system": "System",

    # Overview
    "overview.title": "Overview",
    "overview.status.applied": "Virtual location is active",
    "overview.status.cleared": "System location is in use",
    "overview.status.unknown": "Status unknown",
    "overview.status.applied.body": "Applications that read GeoClue receive the point below.",
    "overview.status.cleared.body": "No mock is applied. Applications receive whatever the system reports.",
    "overview.target": "Target location",
    "overview.system": "System reported location",
    "overview.coordinates": "Coordinates",
    "overview.accuracy": "Accuracy",
    "overview.altitude": "Altitude",
    "overview.applied_at": "Applied",
    "overview.never_applied": "Not applied yet",
    "overview.apply": "Apply and verify",
    "overview.verify": "Verify only",
    "overview.clear": "Stop mocking",
    "overview.probe.hint": "Click verify to read what GeoClue actually returns.",
    "overview.probe.empty": "No reading yet",
    "overview.match": "System reading matches the configured point",
    "overview.mismatch": "System reading differs by {distance} m",
    "overview.drift": "Drift radius",
    "overview.drift.hint": "0 m pins the point exactly. Larger values jitter around it.",

    # Location page
    "location.title": "Set location",
    "location.name": "Location name",
    "location.name.placeholder": "e.g. Home, Office, Tokyo Station",
    "location.latitude": "Latitude",
    "location.longitude": "Longitude",
    "location.altitude": "Altitude (m)",
    "location.accuracy": "Accuracy radius (m)",
    "location.paste": "Paste coordinates or a maps link",
    "location.paste.placeholder": "51.5074,-0.1278 · 51°30'26.6\"N 0°127'39.9\"W · maps URL",
    "location.parse": "Use this point",
    "location.parse.ok": "Point loaded: {coords}",
    "location.parse.fail": "Could not read coordinates from that text.",
    "location.search": "Address search",
    "location.search.placeholder": "Search an address or place",
    "location.search.button": "Search",
    "location.search.empty": "Enter something to search for.",
    "location.search.no_results": "No results.",
    "location.search.failed": "Search failed: {reason}",
    "location.search.provider": "Provider",
    "location.search.provider.nominatim": "OpenStreetMap · no key",
    "location.search.provider.google": "Google Geocoding · key required",
    "location.search.key_hint": "The key is stored for this user only and never written to the log or exports.",
    "location.save_favourite": "Save to favourites",
    "location.result": "{count} result(s). Pick one to load it.",
    "location.map": "Map",
    "location.map.hint": "Click the map to pick a point.",
    "location.map.unavailable": "Map tiles need a network connection.",
    "location.map.attribution": "© OpenStreetMap contributors",

    # Favourites
    "favourites.title": "Favourites",
    "favourites.empty": "No saved places yet.",
    "favourites.empty.body": "Save a point from the location page to reuse it later.",
    "favourites.use": "Load",
    "favourites.apply": "Apply",
    "favourites.remove": "Remove",
    "favourites.removed": "Removed {name}",
    "favourites.undo": "Undo",
    "favourites.import": "Import",
    "favourites.export": "Export",
    "favourites.import.done": "Imported {count} place(s).",
    "favourites.import.failed": "That file has no usable favourites.",
    "favourites.export.done": "Exported to {path}",
    "favourites.limit": "Up to {count} places are kept.",

    # Logs
    "logs.title": "Operation log",
    "logs.empty": "Nothing recorded yet.",
    "logs.clear": "Clear log",
    "logs.cleared": "Log cleared.",

    # Settings
    "settings.title": "Settings",
    "settings.appearance": "Appearance",
    "settings.language": "Language",
    "settings.language.hint": "Auto follows the desktop's preferred language.",
    "settings.theme": "Theme",
    "settings.theme.system": "Follow system",
    "settings.theme.light": "Light",
    "settings.theme.dark": "Dark",
    "settings.accent": "Accent colour",
    "settings.accent.mint": "Mint",
    "settings.accent.ocean": "Ocean",
    "settings.accent.violet": "Violet",
    "settings.accent.amber": "Amber",
    "settings.font_scale": "Interface scale",
    "settings.behaviour": "Startup and window",
    "settings.autostart": "Start when I log in",
    "settings.close_to_tray": "Closing the window keeps the app in the tray",
    "settings.close_to_tray.hint": "Right-click the tray icon and choose Quit to exit completely.",
    "settings.search": "Address search",
    "settings.google_key": "Google Geocoding API key",
    "settings.google_key.hint": "Only used when Google is the selected provider.",
    "settings.keyring": "Stored in the system keyring",
    "settings.keyfile": "Stored in a 0600 file (no keyring available)",
    "settings.saved": "Settings saved.",
    "settings.upstream": "Design based on Sarab Desktop",

    # Setup & repair
    "setup.title": "Setup & repair",
    "setup.intro": "These checks describe how this machine serves location data to applications.",
    "setup.check.geoclue": "GeoClue service",
    "setup.check.helper": "Helper daemon",
    "setup.check.geolocation": "Location file",
    "setup.check.dropin": "GeoClue drop-in",
    "setup.check.gnome": "Desktop location switch",
    "setup.check.backend": "Backend",
    "setup.state.ok": "OK",
    "setup.state.missing": "Missing",
    "setup.state.off": "Off",
    "setup.state.inactive": "Inactive",
    "setup.state.unknown": "Unknown",
    "setup.repair": "Reinstall backend files",
    "setup.repair.hint": "Rewrites the drop-in and restarts GeoClue without changing your point.",
    "setup.repair.done": "Backend files rewritten.",
    "setup.gnome.hint": "Turn on Settings → Privacy → Location. GeoClue refuses every client while this is off.",
    "setup.gnome.open": "Open Location settings",
    "setup.gnome.no_panel": "Could not open the Settings panel; look for Privacy → Location.",
    "setup.exit": "Exit",
    "setup.exit.quit": "Quit Virtual Location",
    "setup.exit.quit.hint": "Stops this window only. The virtual location keeps running.",
    "setup.exit.hide": "Hide to background",
    "setup.exit.hide.hint": "Same as closing the window when the tray is enabled.",
    "setup.exit.hide.button": "Hide",
    "setup.daemon.missing": "The helper daemon is not running. Install the package, then reopen this page.",
    "setup.explain.geoclue": "GeoClue 2 is the service every desktop application asks for a location.",
    "setup.explain.static": "The static source reads /etc/geolocation and reports it as a fix.",
    "setup.explain.dropin": "The drop-in enables the static source and disables live Wi-Fi, modem and GeoIP sources.",

    # Generic
    "common.cancel": "Cancel",
    "common.close": "Close",
    "common.quit": "Quit",
    "common.show": "Show window",
    "common.copy": "Copy",
    "common.copied": "Copied to clipboard.",
    "common.working": "Working…",
    "common.metres": "{value} m",
    "common.unknown": "—",
    "common.error": "Something went wrong",
    "common.auth_cancelled": "Authentication was cancelled.",
    "common.unavailable": "The helper daemon could not be reached.",
    "common.loading": "Loading…",

    # Tray
    "tray.tooltip": "Virtual Location — {status}",
    "tray.status.applied": "mocking {coords}",
    "tray.status.cleared": "system location",
    "tray.apply_last": "Apply last point",
    "tray.clear": "Stop mocking",

    # Errors
    "error.invalid_coordinates": "That latitude/longitude pair is not valid.",
    "error.invalid_accuracy": "Accuracy must be between 1 and 100000 metres.",
    "error.helper_failed": "The helper refused the change: {reason}",
    "error.title": "Change not applied",
}

ZH_CN: dict[str, str] = {
    "app.title": "虚拟定位",
    "app.subtitle": "GeoClue 定位控制",
    "nav.location": "定位",
    "nav.favourites": "位置收藏",
    "nav.logs": "操作记录",
    "nav.settings": "设置",
    "nav.setup": "安装与修复",
    "nav.overview": "概览",
    "nav.section.location": "定位",
    "nav.section.system": "系统",

    "overview.title": "概览",
    "overview.status.applied": "虚拟定位已生效",
    "overview.status.cleared": "正在使用系统定位",
    "overview.status.unknown": "状态未知",
    "overview.status.applied.body": "读取 GeoClue 的应用会收到下面这个坐标。",
    "overview.status.cleared.body": "尚未应用虚拟位置，应用会收到系统实际读到的位置。",
    "overview.target": "目标位置",
    "overview.system": "系统实际读数",
    "overview.coordinates": "坐标",
    "overview.accuracy": "精度",
    "overview.altitude": "海拔",
    "overview.applied_at": "应用时间",
    "overview.never_applied": "尚未应用",
    "overview.apply": "应用并核验",
    "overview.verify": "仅核验",
    "overview.clear": "停止虚拟定位",
    "overview.probe.hint": "点击核验，读取 GeoClue 实际返回的位置。",
    "overview.probe.empty": "尚无读数",
    "overview.match": "系统读数与目标坐标一致",
    "overview.mismatch": "系统读数相差 {distance} 米",
    "overview.drift": "漂移半径",
    "overview.drift.hint": "0 米表示精确定点；数值越大，坐标在半径内抖动。",

    "location.title": "设置位置",
    "location.name": "位置名称",
    "location.name.placeholder": "例如：家、公司、东京站",
    "location.latitude": "纬度 Latitude",
    "location.longitude": "经度 Longitude",
    "location.altitude": "海拔 / 米",
    "location.accuracy": "精度半径 / 米",
    "location.paste": "粘贴坐标或地图链接",
    "location.paste.placeholder": "51.5074,-0.1278 · 51°30'26.6\"N 0°07'39.9\"W · 地图链接",
    "location.parse": "使用该坐标",
    "location.parse.ok": "已载入坐标：{coords}",
    "location.parse.fail": "无法从这段文字中解析出坐标。",
    "location.search": "地址搜索",
    "location.search.placeholder": "搜索地址或地点",
    "location.search.button": "搜索",
    "location.search.empty": "请先输入要搜索的内容。",
    "location.search.no_results": "没有找到结果。",
    "location.search.failed": "搜索失败：{reason}",
    "location.search.provider": "搜索服务",
    "location.search.provider.nominatim": "OpenStreetMap · 免 Key",
    "location.search.provider.google": "Google 地址查询 · 需要 Key",
    "location.search.key_hint": "Key 仅保存在当前用户下，不会写入操作记录或收藏导出文件。",
    "location.save_favourite": "存入收藏",
    "location.result": "共 {count} 个结果。选中后载入编辑。",
    "location.map": "地图",
    "location.map.hint": "点击地图选取位置。",
    "location.map.unavailable": "地图切片需要联网。",
    "location.map.attribution": "© OpenStreetMap 贡献者",

    "favourites.title": "位置收藏",
    "favourites.empty": "还没有收藏的地点。",
    "favourites.empty.body": "在定位页保存一个坐标，之后就能重复使用。",
    "favourites.use": "载入",
    "favourites.apply": "应用",
    "favourites.remove": "移除",
    "favourites.removed": "已移除 {name}",
    "favourites.undo": "撤销",
    "favourites.import": "导入",
    "favourites.export": "导出",
    "favourites.import.done": "已导入 {count} 个地点。",
    "favourites.import.failed": "该文件中没有可用的收藏。",
    "favourites.export.done": "已导出到 {path}",
    "favourites.limit": "最多保留 {count} 个地点。",

    "logs.title": "操作记录",
    "logs.empty": "暂无记录。",
    "logs.clear": "清空记录",
    "logs.cleared": "记录已清空。",

    "settings.title": "设置",
    "settings.appearance": "外观与语言",
    "settings.language": "界面语言",
    "settings.language.hint": "自动模式会跟随桌面首选语言。",
    "settings.theme": "外观",
    "settings.theme.system": "跟随系统",
    "settings.theme.light": "日间",
    "settings.theme.dark": "夜间",
    "settings.accent": "强调色",
    "settings.accent.mint": "薄荷绿",
    "settings.accent.ocean": "海洋蓝",
    "settings.accent.violet": "紫罗兰",
    "settings.accent.amber": "琥珀金",
    "settings.font_scale": "界面缩放",
    "settings.behaviour": "启动与窗口",
    "settings.autostart": "登录时自动启动",
    "settings.close_to_tray": "关闭窗口时保留在托盘",
    "settings.close_to_tray.hint": "要完全退出，请右键托盘图标选择“退出”。",
    "settings.search": "地址搜索",
    "settings.google_key": "Google Geocoding API Key",
    "settings.google_key.hint": "仅在选择 Google 服务时使用。",
    "settings.keyring": "保存在系统密钥环",
    "settings.keyfile": "保存在权限 0600 的文件（无密钥环）",
    "settings.saved": "设置已保存。",
    "settings.upstream": "设计参照 Sarab Desktop",

    "setup.title": "安装与修复",
    "setup.intro": "以下检查说明这台机器如何向应用提供定位。",
    "setup.check.geoclue": "GeoClue 服务",
    "setup.check.helper": "特权守护进程",
    "setup.check.geolocation": "定位文件",
    "setup.check.dropin": "GeoClue 覆盖配置",
    "setup.check.gnome": "桌面定位总开关",
    "setup.check.backend": "后端",
    "setup.state.ok": "正常",
    "setup.state.missing": "缺失",
    "setup.state.off": "已关闭",
    "setup.state.inactive": "未运行",
    "setup.state.unknown": "未知",
    "setup.repair": "重装后端文件",
    "setup.repair.hint": "重写覆盖配置并重启 GeoClue，不会改动当前坐标。",
    "setup.repair.done": "后端文件已重写。",
    "setup.gnome.hint": "请打开 设置 → 隐私 → 位置。该开关关闭时，GeoClue 会拒绝所有客户端。",
    "setup.gnome.open": "打开定位设置",
    "setup.gnome.no_panel": "无法打开设置面板，请手动查找 设置 → 隐私 → 位置。",
    "setup.exit": "退出",
    "setup.exit.quit": "退出虚拟定位界面",
    "setup.exit.quit.hint": "只关闭本窗口，虚拟定位继续运行。",
    "setup.exit.hide": "隐藏到后台",
    "setup.exit.hide.hint": "与点击关闭按钮效果相同（托盘可用时）。",
    "setup.exit.hide.button": "隐藏",
    "setup.daemon.missing": "特权守护进程未运行。请安装软件包后重新打开本页。",
    "setup.explain.geoclue": "GeoClue 2 是桌面应用获取定位的服务。",
    "setup.explain.static": "static 源读取 /etc/geolocation，并把它当作真实定位上报。",
    "setup.explain.dropin": "覆盖配置启用 static 源，并关闭 Wi-Fi、模组与 GeoIP 等真实来源。",

    "common.cancel": "取消",
    "common.close": "关闭",
    "common.quit": "退出",
    "common.show": "显示窗口",
    "common.copy": "复制",
    "common.copied": "已复制到剪贴板。",
    "common.working": "处理中…",
    "common.metres": "{value} 米",
    "common.unknown": "—",
    "common.error": "操作未完成",
    "common.auth_cancelled": "已取消认证。",
    "common.unavailable": "无法连接特权守护进程。",
    "common.loading": "载入中…",

    "tray.tooltip": "虚拟定位 — {status}",
    "tray.status.applied": "正在虚拟定位 {coords}",
    "tray.status.cleared": "系统定位",
    "tray.apply_last": "应用上次坐标",
    "tray.clear": "停止虚拟定位",

    "error.invalid_coordinates": "经纬度不合法。",
    "error.invalid_accuracy": "精度需在 1 至 100000 米之间。",
    "error.helper_failed": "特权守护进程拒绝了本次修改：{reason}",
    "error.title": "修改未生效",
}

ZH_TW: dict[str, str] = {
    "app.title": "虛擬定位",
    "app.subtitle": "GeoClue 定位控制",
    "nav.location": "定位",
    "nav.favourites": "位置收藏",
    "nav.logs": "操作紀錄",
    "nav.settings": "設定",
    "nav.setup": "安裝與修復",
    "nav.overview": "概覽",
    "nav.section.location": "定位",
    "nav.section.system": "系統",

    "overview.title": "概覽",
    "overview.status.applied": "虛擬定位已生效",
    "overview.status.cleared": "正在使用系統定位",
    "overview.status.unknown": "狀態未知",
    "overview.status.applied.body": "讀取 GeoClue 的應用程式會收到下列座標。",
    "overview.status.cleared.body": "尚未套用虛擬位置，應用程式會收到系統實際讀到的位置。",
    "overview.target": "目標位置",
    "overview.system": "系統實際讀數",
    "overview.coordinates": "座標",
    "overview.accuracy": "精度",
    "overview.altitude": "海拔",
    "overview.applied_at": "套用時間",
    "overview.never_applied": "尚未套用",
    "overview.apply": "套用並驗證",
    "overview.verify": "僅驗證",
    "overview.clear": "停止虛擬定位",
    "overview.probe.hint": "點擊驗證，讀取 GeoClue 實際傳回的位置。",
    "overview.probe.empty": "尚無讀數",
    "overview.match": "系統讀數與目標座標一致",
    "overview.mismatch": "系統讀數相差 {distance} 公尺",
    "overview.drift": "漂移半徑",
    "overview.drift.hint": "0 公尺表示精確定點；數值越大，座標在半徑內跳動。",

    "location.title": "設定位置",
    "location.name": "位置名稱",
    "location.name.placeholder": "例如：家、公司、東京站",
    "location.latitude": "緯度 Latitude",
    "location.longitude": "經度 Longitude",
    "location.altitude": "海拔 / 公尺",
    "location.accuracy": "精度半徑 / 公尺",
    "location.paste": "貼上座標或地圖連結",
    "location.paste.placeholder": "51.5074,-0.1278 · 51°30'26.6\"N 0°07'39.9\"W · 地圖連結",
    "location.parse": "使用此座標",
    "location.parse.ok": "已載入座標：{coords}",
    "location.parse.fail": "無法從這段文字解析出座標。",
    "location.search": "地址搜尋",
    "location.search.placeholder": "搜尋地址或地點",
    "location.search.button": "搜尋",
    "location.search.empty": "請先輸入要搜尋的內容。",
    "location.search.no_results": "找不到結果。",
    "location.search.failed": "搜尋失敗：{reason}",
    "location.search.provider": "搜尋服務",
    "location.search.provider.nominatim": "OpenStreetMap · 免 Key",
    "location.search.provider.google": "Google 地址查詢 · 需要 Key",
    "location.search.key_hint": "Key 僅儲存在目前使用者下，不會寫入操作紀錄或收藏匯出檔。",
    "location.save_favourite": "存入收藏",
    "location.result": "共 {count} 個結果。選取後載入編輯。",
    "location.map": "地圖",
    "location.map.hint": "點擊地圖選取位置。",
    "location.map.unavailable": "地圖圖磚需要連網。",
    "location.map.attribution": "© OpenStreetMap 貢獻者",

    "favourites.title": "位置收藏",
    "favourites.empty": "還沒有收藏的地點。",
    "favourites.empty.body": "在定位頁儲存一個座標，之後就能重複使用。",
    "favourites.use": "載入",
    "favourites.apply": "套用",
    "favourites.remove": "移除",
    "favourites.removed": "已移除 {name}",
    "favourites.undo": "復原",
    "favourites.import": "匯入",
    "favourites.export": "匯出",
    "favourites.import.done": "已匯入 {count} 個地點。",
    "favourites.import.failed": "該檔案中沒有可用的收藏。",
    "favourites.export.done": "已匯出到 {path}",
    "favourites.limit": "最多保留 {count} 個地點。",

    "logs.title": "操作紀錄",
    "logs.empty": "尚無紀錄。",
    "logs.clear": "清空紀錄",
    "logs.cleared": "紀錄已清空。",

    "settings.title": "設定",
    "settings.appearance": "外觀與語言",
    "settings.language": "介面語言",
    "settings.language.hint": "自動模式會跟隨桌面偏好語言。",
    "settings.theme": "外觀",
    "settings.theme.system": "跟隨系統",
    "settings.theme.light": "日間",
    "settings.theme.dark": "夜間",
    "settings.accent": "強調色",
    "settings.accent.mint": "薄荷綠",
    "settings.accent.ocean": "海洋藍",
    "settings.accent.violet": "紫羅蘭",
    "settings.accent.amber": "琥珀金",
    "settings.font_scale": "介面縮放",
    "settings.behaviour": "啟動與視窗",
    "settings.autostart": "登入時自動啟動",
    "settings.close_to_tray": "關閉視窗時保留在系統匣",
    "settings.close_to_tray.hint": "要完全結束，請右鍵點擊系統匣圖示並選擇「結束」。",
    "settings.search": "地址搜尋",
    "settings.google_key": "Google Geocoding API Key",
    "settings.google_key.hint": "僅在選用 Google 服務時使用。",
    "settings.keyring": "儲存在系統金鑰環",
    "settings.keyfile": "儲存在權限 0600 的檔案（無金鑰環）",
    "settings.saved": "設定已儲存。",
    "settings.upstream": "設計參照 Sarab Desktop",

    "setup.title": "安裝與修復",
    "setup.intro": "以下檢查說明這台機器如何向應用程式提供定位。",
    "setup.check.geoclue": "GeoClue 服務",
    "setup.check.helper": "特權常駐程式",
    "setup.check.geolocation": "定位檔案",
    "setup.check.dropin": "GeoClue 覆寫設定",
    "setup.check.gnome": "桌面定位總開關",
    "setup.check.backend": "後端",
    "setup.state.ok": "正常",
    "setup.state.missing": "缺少",
    "setup.state.off": "已關閉",
    "setup.state.inactive": "未執行",
    "setup.state.unknown": "未知",
    "setup.repair": "重裝後端檔案",
    "setup.repair.hint": "重寫覆寫設定並重新啟動 GeoClue，不會改動目前座標。",
    "setup.repair.done": "後端檔案已重寫。",
    "setup.gnome.hint": "請開啟 設定 → 隱私 → 位置。此開關關閉時，GeoClue 會拒絕所有用戶端。",
    "setup.gnome.open": "開啟定位設定",
    "setup.gnome.no_panel": "無法開啟設定面板，請手動尋找 設定 → 隱私 → 位置。",
    "setup.exit": "結束",
    "setup.exit.quit": "結束虛擬定位介面",
    "setup.exit.quit.hint": "只關閉本視窗，虛擬定位繼續運作。",
    "setup.exit.hide": "隱藏到背景",
    "setup.exit.hide.hint": "與點擊關閉按鈕效果相同（系統匣可用時）。",
    "setup.exit.hide.button": "隱藏",
    "setup.daemon.missing": "特權常駐程式未執行。請安裝套件後重新開啟本頁。",
    "setup.explain.geoclue": "GeoClue 2 是桌面應用程式取得定位的服務。",
    "setup.explain.static": "static 來源讀取 /etc/geolocation，並將它當作真實定位回報。",
    "setup.explain.dropin": "覆寫設定啟用 static 來源，並關閉 Wi-Fi、模組與 GeoIP 等真實來源。",

    "common.cancel": "取消",
    "common.close": "關閉",
    "common.quit": "結束",
    "common.show": "顯示視窗",
    "common.copy": "複製",
    "common.copied": "已複製到剪貼簿。",
    "common.working": "處理中…",
    "common.metres": "{value} 公尺",
    "common.unknown": "—",
    "common.error": "操作未完成",
    "common.auth_cancelled": "已取消驗證。",
    "common.unavailable": "無法連線特權常駐程式。",
    "common.loading": "載入中…",

    "tray.tooltip": "虛擬定位 — {status}",
    "tray.status.applied": "正在虛擬定位 {coords}",
    "tray.status.cleared": "系統定位",
    "tray.apply_last": "套用上次座標",
    "tray.clear": "停止虛擬定位",

    "error.invalid_coordinates": "經緯度不合法。",
    "error.invalid_accuracy": "精度需在 1 至 100000 公尺之間。",
    "error.helper_failed": "特權常駐程式拒絕了本次修改：{reason}",
    "error.title": "修改未生效",
}

JA: dict[str, str] = {
    "app.title": "仮想位置情報",
    "app.subtitle": "GeoClue 位置制御",
    "nav.location": "位置",
    "nav.favourites": "お気に入り",
    "nav.logs": "操作ログ",
    "nav.settings": "設定",
    "nav.setup": "セットアップと修復",
    "nav.overview": "概要",
    "nav.section.location": "位置",
    "nav.section.system": "システム",

    "overview.title": "概要",
    "overview.status.applied": "仮想位置が有効です",
    "overview.status.cleared": "システムの位置情報を使用中",
    "overview.status.unknown": "状態を取得できません",
    "overview.status.applied.body": "GeoClue を読むアプリには下記の座標が返ります。",
    "overview.status.cleared.body": "仮想位置は未適用です。アプリにはシステムの実測値が返ります。",
    "overview.target": "目標位置",
    "overview.system": "システムの実測値",
    "overview.coordinates": "座標",
    "overview.accuracy": "精度",
    "overview.altitude": "標高",
    "overview.applied_at": "適用日時",
    "overview.never_applied": "未適用",
    "overview.apply": "適用して検証",
    "overview.verify": "検証のみ",
    "overview.clear": "仮想位置を停止",
    "overview.probe.hint": "検証を押すと GeoClue が実際に返す位置を読み取ります。",
    "overview.probe.empty": "まだ測定値がありません",
    "overview.match": "システムの測定値は設定座標と一致しています",
    "overview.mismatch": "システムの測定値が {distance} m ずれています",
    "overview.drift": "ドリフト半径",
    "overview.drift.hint": "0 m は正確に固定します。大きくすると半径内で揺らぎます。",

    "location.title": "位置を設定",
    "location.name": "地点名",
    "location.name.placeholder": "例：自宅、会社、東京駅",
    "location.latitude": "緯度 Latitude",
    "location.longitude": "経度 Longitude",
    "location.altitude": "標高 / m",
    "location.accuracy": "精度半径 / m",
    "location.paste": "座標または地図リンクを貼り付け",
    "location.paste.placeholder": "51.5074,-0.1278 · 51°30'26.6\"N 0°07'39.9\"W · 地図 URL",
    "location.parse": "この座標を使う",
    "location.parse.ok": "座標を読み込みました：{coords}",
    "location.parse.fail": "このテキストから座標を読み取れませんでした。",
    "location.search": "住所検索",
    "location.search.placeholder": "住所や地名を検索",
    "location.search.button": "検索",
    "location.search.empty": "検索語を入力してください。",
    "location.search.no_results": "結果がありません。",
    "location.search.failed": "検索に失敗しました：{reason}",
    "location.search.provider": "検索プロバイダー",
    "location.search.provider.nominatim": "OpenStreetMap · キー不要",
    "location.search.provider.google": "Google ジオコーディング · キー必須",
    "location.search.key_hint": "キーはこのユーザーのみに保存され、ログやエクスポートには書き出されません。",
    "location.save_favourite": "お気に入りに保存",
    "location.result": "{count} 件の結果。選択すると読み込みます。",
    "location.map": "地図",
    "location.map.hint": "地図をクリックして位置を選択します。",
    "location.map.unavailable": "地図タイルにはネットワーク接続が必要です。",
    "location.map.attribution": "© OpenStreetMap 貢献者",

    "favourites.title": "お気に入り",
    "favourites.empty": "保存した地点はまだありません。",
    "favourites.empty.body": "位置ページで座標を保存すると再利用できます。",
    "favourites.use": "読み込み",
    "favourites.apply": "適用",
    "favourites.remove": "削除",
    "favourites.removed": "{name} を削除しました",
    "favourites.undo": "元に戻す",
    "favourites.import": "インポート",
    "favourites.export": "エクスポート",
    "favourites.import.done": "{count} 件の地点をインポートしました。",
    "favourites.import.failed": "このファイルに有効なお気に入りはありません。",
    "favourites.export.done": "{path} にエクスポートしました",
    "favourites.limit": "最大 {count} 件まで保存できます。",

    "logs.title": "操作ログ",
    "logs.empty": "記録はまだありません。",
    "logs.clear": "ログを消去",
    "logs.cleared": "ログを消去しました。",

    "settings.title": "設定",
    "settings.appearance": "外観と言語",
    "settings.language": "表示言語",
    "settings.language.hint": "自動ではデスクトップの優先言語に従います。",
    "settings.theme": "テーマ",
    "settings.theme.system": "システムに従う",
    "settings.theme.light": "ライト",
    "settings.theme.dark": "ダーク",
    "settings.accent": "アクセント色",
    "settings.accent.mint": "ミント",
    "settings.accent.ocean": "オーシャン",
    "settings.accent.violet": "バイオレット",
    "settings.accent.amber": "アンバー",
    "settings.font_scale": "表示倍率",
    "settings.behaviour": "起動とウィンドウ",
    "settings.autostart": "ログイン時に自動起動",
    "settings.close_to_tray": "閉じてもトレイに残す",
    "settings.close_to_tray.hint": "完全に終了するにはトレイアイコンを右クリックして「終了」を選びます。",
    "settings.search": "住所検索",
    "settings.google_key": "Google Geocoding API キー",
    "settings.google_key.hint": "プロバイダーが Google のときのみ使用します。",
    "settings.keyring": "システムキーリングに保存",
    "settings.keyfile": "権限 0600 のファイルに保存（キーリングなし）",
    "settings.saved": "設定を保存しました。",
    "settings.upstream": "Sarab Desktop の設計を参照",

    "setup.title": "セットアップと修復",
    "setup.intro": "このマシンがアプリに位置情報をどう提供しているかを確認します。",
    "setup.check.geoclue": "GeoClue サービス",
    "setup.check.helper": "特権ヘルパー",
    "setup.check.geolocation": "位置ファイル",
    "setup.check.dropin": "GeoClue ドロップイン",
    "setup.check.gnome": "デスクトップの位置スイッチ",
    "setup.check.backend": "バックエンド",
    "setup.state.ok": "正常",
    "setup.state.missing": "不足",
    "setup.state.off": "オフ",
    "setup.state.inactive": "停止中",
    "setup.state.unknown": "不明",
    "setup.repair": "バックエンドを再インストール",
    "setup.repair.hint": "座標は変えずにドロップインを書き直し、GeoClue を再起動します。",
    "setup.repair.done": "バックエンドを書き直しました。",
    "setup.gnome.hint": "設定 → プライバシー → 位置情報をオンにしてください。オフの間は GeoClue がすべての要求を拒否します。",
    "setup.gnome.open": "位置情報の設定を開く",
    "setup.gnome.no_panel": "設定パネルを開けませんでした。設定 → プライバシー → 位置情報を確認してください。",
    "setup.exit": "終了",
    "setup.exit.quit": "仮想位置情報を終了",
    "setup.exit.quit.hint": "このウィンドウのみ終了します。仮想位置は動作を続けます。",
    "setup.exit.hide": "バックグラウンドに隠す",
    "setup.exit.hide.hint": "トレイが有効なときの閉じるボタンと同じ動作です。",
    "setup.exit.hide.button": "隠す",
    "setup.daemon.missing": "特権ヘルパーが動作していません。パッケージを導入してから再度開いてください。",
    "setup.explain.geoclue": "GeoClue 2 はデスクトップアプリが位置を問い合わせるサービスです。",
    "setup.explain.static": "static ソースは /etc/geolocation を読み、実際の測位として報告します。",
    "setup.explain.dropin": "ドロップインは static ソースを有効にし、Wi-Fi・モデム・GeoIP を無効にします。",

    "common.cancel": "キャンセル",
    "common.close": "閉じる",
    "common.quit": "終了",
    "common.show": "ウィンドウを表示",
    "common.copy": "コピー",
    "common.copied": "クリップボードにコピーしました。",
    "common.working": "処理中…",
    "common.metres": "{value} m",
    "common.unknown": "—",
    "common.error": "処理を完了できませんでした",
    "common.auth_cancelled": "認証がキャンセルされました。",
    "common.unavailable": "特権ヘルパーに接続できません。",
    "common.loading": "読み込み中…",

    "tray.tooltip": "仮想位置情報 — {status}",
    "tray.status.applied": "{coords} で仮想化中",
    "tray.status.cleared": "システム位置",
    "tray.apply_last": "前回の座標を適用",
    "tray.clear": "仮想位置を停止",

    "error.invalid_coordinates": "緯度・経度が不正です。",
    "error.invalid_accuracy": "精度は 1〜100000 m の範囲で指定してください。",
    "error.helper_failed": "特権ヘルパーが変更を拒否しました：{reason}",
    "error.title": "変更は適用されませんでした",
}

CATALOGUES: dict[str, dict[str, str]] = {
    "en-US": EN,
    "zh-CN": ZH_CN,
    "zh-TW": ZH_TW,
    "ja-JP": JA,
}


# --------------------------------------------------------------------------
# Runtime
# --------------------------------------------------------------------------


def detect_system_language() -> str:
    """Map the desktop locale onto one of our four catalogues."""

    for variable in ("LC_ALL", "LC_MESSAGES", "LANG", "LANGUAGE"):
        raw = os.environ.get(variable, "")
        if not raw:
            continue
        # LANGUAGE may be a colon-separated priority list.
        for candidate in raw.split(":"):
            tag = candidate.strip().replace("_", "-")
            if not tag:
                continue
            lowered = tag.lower()
            if lowered.startswith("zh"):
                # zh-Hant / zh-TW / zh-HK → Traditional; everything else → Simplified
                if any(marker in lowered for marker in ("hant", "-tw", "-hk", "-mo")):
                    return "zh-TW"
                return "zh-CN"
            if lowered.startswith("ja"):
                return "ja-JP"
            if lowered.startswith("en"):
                return "en-US"
    return "en-US"


class Translator:
    """Look up strings, falling back across catalogues."""

    def __init__(self, language: str = "auto") -> None:
        self._listeners: list[Callable[[], None]] = []
        self._language = "en-US"
        self.resolve(language)

    # -- language ---------------------------------------------------------

    @property
    def language(self) -> str:
        return self._language

    def resolve(self, preference: str) -> str:
        if preference == "auto" or preference not in CATALOGUES:
            resolved = detect_system_language()
        else:
            resolved = preference
        if resolved not in CATALOGUES:
            resolved = "en-US"
        self._language = resolved
        return resolved

    def connect_changed(self, callback: Callable[[], None]) -> None:
        self._listeners.append(callback)

    def _notify(self) -> None:
        for callback in list(self._listeners):
            try:
                callback()
            except Exception:  # noqa: BLE001 - a bad listener must not break i18n
                log.exception("translation listener failed")

    def set_preference(self, preference: str) -> None:
        previous = self._language
        self.resolve(preference)
        if self._language != previous:
            self._notify()

    # -- lookup -----------------------------------------------------------

    def __call__(self, key: str, **kwargs: Any) -> str:
        catalogue = CATALOGUES.get(self._language, EN)
        text = catalogue.get(key)
        if text is None:
            text = EN.get(key)
        if text is None:
            log.debug("missing translation key: %s", key)
            return key
        if kwargs:
            try:
                return text.format(**kwargs)
            except (KeyError, IndexError, ValueError):
                return text
        return text

    def has(self, key: str) -> bool:
        return key in CATALOGUES.get(self._language, {}) or key in EN
