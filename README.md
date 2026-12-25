# GPX Map

把散步、跑步、徒步、骑行或旅行的 GPX 记录合成一张足迹地图。往返路段尽量只画一次，保留岔路和断点。打开 **一个离线 HTML 文件**，就能拖动、缩放或逐段点亮路线。

![巴黎模拟轨迹的地图效果](examples/preview.jpg)

上图为巴黎底图上的四条人工模拟轨迹，仅演示路线合并。底图来自 [OpenFreeMap](https://openfreemap.org/) · [© OpenMapTiles](https://openmaptiles.org/) · [© OpenStreetMap contributors](https://www.openstreetmap.org/copyright)。

### 按需导出 MP4

默认只生成 HTML，浏览地图和播放动画都不会生成视频。要保存视频，请在桌面 Chrome 或 Edge 中打开本地 HTML，选择城市和配色，点击 **MP4 → 选择画幅 → 开始导出 → 保存 MP4**。浏览器需要支持 WebCodecs 的 H.264 编码。如果云端预览限制编码或下载，请先下载 HTML 到本地。

可选横屏 1920 × 1080 或竖屏 1080 × 1920。视频为 30 fps、15 秒、无声，使用当前城市完整视野和配色。前 13 秒逐段点亮，探索里程从零同步增长，最后停留 2 秒。按钮和选择器不会出现在视频里。编码在本机完成。

如需从命令行明确导出视频，仅对自己生成的可信 HTML 运行以下命令。可选脚本会使用 Playwright 调用本机 Chrome，不影响常规地图生成。

```bash
uv run --python 3.11 scripts/export_mp4.py outputs/map.html -o outputs/map.mp4
uv run --python 3.11 scripts/export_mp4.py outputs/cities.html --city 上海 --theme blue --portrait -o outputs/shanghai.mp4
```

多城市地图需要传入 `--city`。默认使用薄荷夜色和横屏。可通过环境变量 `CHROME_PATH` 指定浏览器程序路径。

### 在一张地图里切换城市

按城市组织父目录。一级子文件夹名用作城市名称，里面可以继续按年份或活动分类。

```text
trips/
├── 上海/
│   └── 徒步/first.gpx
└── 杭州/
    ├── west-lake.gpx
    └── run.gpx
```

```bash
uv run --python 3.11 scripts/build.py ./trips --by-city --library ./library -o outputs/cities.html
```

在页面上方选择城市。切换时暂停播放，显示新城市的全图和探索里程，保留配色。每个城市独立投影、合并和计量。只有一个城市时不显示下拉框。文件夹名决定分组，跨城轨迹不会自动拆分。所有城市都嵌入同一份 HTML，分享时会包含全部城市。

后续继续用 `--by-city` 和同一个 `--library`。新批次可以只包含一个城市，原有城市仍会保留。同名文件夹合并，父目录里未分类的 GPX 会触发提示。普通模式和城市模式使用独立档案；已有普通模式用户首次切换时，请将原始 GPX 也放入对应城市文件夹。

### 五套配色

在地图的配色栏选择 **薄荷夜色、暮色琥珀、紫罗兰、暖白纸笺、晴海蓝**。底图、路线、文字和控件同步换色，播放进度、里程、缩放和位置都会保留。默认使用薄荷夜色。也可以在打开 HTML 时给地址加上 `#mint`、`#amber`、`#violet`、`#paper` 或 `#blue` 指定初始配色。

### 探索里程

地图只显示去重后的探索里程。打开时显示全图和总值，点击「点亮路线」后从 0.00 km 开始。数字按实际点亮的线段长度增长，同时展开的分支分别计入，断点之间的空隙不计入。暂停时数值保持，点击全图恢复总值。

探索里程根据简化后的路网中心线估算。往返或重复经过的重合路段只计一次，调整合并半径会影响结果。它适合观察足迹覆盖范围，不代表运动设备累计的总距离。

## 安装到 Codex

需要 [uv](https://docs.astral.sh/uv/)、Git 和 curl。以下命令适用于 macOS 和 Linux。

```bash
git clone https://github.com/Luoyuda/gpx-map-skill.git "${CODEX_HOME:-$HOME/.codex}/skills/gpx-map"
```

在 Codex 中打开新会话，附上 GPX 或给出文件夹路径。

> 用 $gpx-map 把这个目录里的徒步记录合成一张地图，标题用「走过的山径」，只生成 HTML。

> 用 $gpx-map 把这次跑步追加到本地的 running 轨迹库，更新足迹地图。

## 独立运行

在仓库根目录执行，uv 会管理 Python 和依赖。下例生成 `outputs/map.html`，用浏览器直接打开即可。

```bash
uv run --python 3.11 scripts/build.py examples/demo.gpx --title "城市漫游" --subtitle "P A R I S   /   D E M O"
```

替换为自己的数据。文件和文件夹可以一起传入。

```bash
uv run --python 3.11 scripts/build.py ./tracks ./today.gpx --title "我的足迹" -o outputs/map.html
```

### 持续更新

使用同一个 `--library` 目录即可保留历史。重复导入相同坐标序列不会新增记录。只需重新制图时，省略输入路径。

```bash
uv run --python 3.11 scripts/build.py ./first-trip --library ./library
uv run --python 3.11 scripts/build.py ./next.gpx --library ./library
uv run --python 3.11 scripts/build.py --library ./library --radius 10
```

| 参数 | 用途 |
| --- | --- |
| `--title` / `--subtitle` | 自定义主标题和副标题 |
| `--radius 14` | 每侧合并半径，单位米。步道密集可调小，宽路往返可调大 |
| `--gap 350` | 相邻坐标距离超过此值时断开，单位米 |
| `--check` | 仅校验输入、统计新增和重复记录 |
| `--no-basemap` | 仅绘制轨迹和网格，跳过地图服务请求 |
| `-o` / `--output` | 指定 HTML 文件，默认写入 `outputs/map.html`，同名文件会被替换 |

### 原理与边界

脚本将 WGS84 轨迹投影到以数据范围为中心的平面，合并线条周围的缓冲区，提取骨架和分支，再根据沿线距离安排动画。真实分段之间的断点保留。播放顺序用于展示路网覆盖，不能还原行程时间。平行小路、紧密环线和交叉口可能被简化，结果不适合导航或计费。

支持 GPX 1.0 / 1.1 的 `trk/trkseg/trkpt`。纯航点、规划路线和其他文件格式需要先转换为实际轨迹。适合单个城市或区域，单组跨度超过约 400 公里请按城市分组或分库。输入纬度需在南北纬 85 度以内。

### 隐私

解析、合并和渲染在本地进行。首次运行时 uv 需要下载依赖。带底图时脚本只按区域请求公开矢量瓦片，地图服务可据此获知大致区域。成品内嵌底图和简化路线，打开时无需联网。分享前请留意路线可能暴露常用地点。

只有显式指定轨迹库才会保存坐标档案与瓦片缓存。档案是压缩文件，未经加密。请保存在个人目录，避免提交到公开仓库。

### 测试

```bash
python3 -m unittest discover -s tests -v
```

测试使用临时目录和模拟轨迹，不请求底图。覆盖分城市增量更新、重复导入、异常文件、断点和标题转义。
