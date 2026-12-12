# agent.md — EPD-nRF5-selfuse 开发者/智能体指南

本文件面向在本仓库中工作的 AI 编码智能体（以及人类开发者）。目标是让任何接手者不必重新逆向
一遍代码，就能安全地编译、修改、验证这个项目。

> 仓库：https://github.com/FloodLi/EPD-nRF5-selfuse （上游为 tsl0922/EPD-nRF5 的二次开发分支）
> 默认分支：`dev`。当前主线只维护 **nRF52811 + SoftDevice S112 + SDK 17.1.0 + GCC** 这一条构建路径。

---

## 1. 这个项目是什么

nRF5x 电子价签（ESL）改造固件：把淘宝/闲鱼常见的 4.2"、5.83"、7.5" 墨水屏价签刷成

- **日历模式**：公历 + 农历 + 节气 + 节假日/调休，按屏分辨率自适应排版；
- **时钟模式**：整页时钟表盘；
- **相框模式**：手机/电脑通过 Web Bluetooth 上传图片 —— 抖动（dithering）在前端
  `js/dithering.js` 完成，固件只负责解压/搬运 1-bit 位图并刷新；
- 附带 BLE OTA（DFU）升级、深度睡眠 + 按键/NFC 唤醒、在线切换屏幕型号与引脚映射。

核心特征：**同一份固件通过 BLE 配置驱动不同尺寸/不同驱动 IC 的屏幕**，不需要为每块屏单独编译。
配置（引脚、型号、显示模式、周起始日）存在 FDS flash 里，掉电保留。

### 硬件目标

| 项 | 值 |
|---|---|
| MCU | nRF52811（默认）/ nRF52810；Keil 工程另支持 nRF51822 / nRF51802 |
| Flash / RAM | 192K / 24K（nRF52811） |
| SoftDevice | S112 v7.3.0（`sd-req`/`sd-id` = `0x126`） |
| 应用 Flash 区间 | `0x19000 .. 0x30000`（链接脚本 `SDK/17.1.0_ddde560/gcc_nrf52.ld`） |
| 应用 RAM 区间 | `0x200022d8`，长度 `0x3d28`（到 `0x20006000`） |
| Bootloader | 位于 `0x29000` 起 —— **应用不得超过 0x29000** |

> ⚠️ Flash 布局是本项目最容易踩的坑：链接脚本给到 `0x30000`，但 bootloader 在 `0x29000`。
> `tools/ci_package.sh` 会检查并告警，但超了之后 `full.hex` 合并必然失败。加功能前先看
> `arm-none-eabi-size` 输出。

---

## 2. 机器环境现状（重要）

**本机（macOS 开发机）没有 `arm-none-eabi-gcc`、`nrfutil`、`nrfjprog`。**

```
$ which arm-none-eabi-gcc nrfutil nrfjprog   → 全部 not found
$ make / python3                             → 存在
```

因此：

- **不要声称在本地编译验证过固件**。固件构建走 GitHub Actions（`.github/workflows/build.yml`）
  或另一台装有工具链的构建机。
- 本地能做的验证：C 语法层面的阅读审查、`python3 tools/merge_hex.py` 自测、
  `python3 -m py_compile` 检查脚本、Web 前端直接用浏览器打开 `html/index.html`。
- 模拟器（`emulator.c`）是 **Windows-only**（`windows.h` / `-lgdi32 -mwindows`），macOS 无法构建。

---

## 3. 目录结构与职责

```
main.c                 应用入口：时钟定时器、BLE 栈、广播、DFU、WDT、睡眠/唤醒、复位原因处理
main.h                 timestamp() / set_timestamp() / sleep_mode_enter() / app_feed_wdt()
emulator.c             Windows 桌面模拟器（调 DrawGUI 画到窗口，仅调试 GUI 排版用）

EPD/
  EPD_config.{h,c}     epd_config_t 定义 + FDS 读写（file 0x0000 / key 0x0001）
  EPD_driver.{h,c}     GPIO/SPI 抽象、UC81xx 与 SSD16xx 命令码枚举、型号表 epd_models[]、epd_init()
  EPD_service.{h,c}    BLE GATT 服务：命令解析、图像写入、RLE 解压、调度 GUI 刷新
  UC81xx.c             UC8159/UC8176/UC8179/JD79668/JD79665 驱动实现 + 具体型号常量
  SSD16xx.c            SSD1619/SSD1677 驱动实现 + 具体型号常量

GUI/
  Adafruit_GFX.{h,c}   自绘 GFX 核心，分页渲染（GFX_begin / GFX_nextPage / GFX_end）
  GUI.{h,c}            日历/时钟排版，DrawGUI() 入口，gui_data_t 定义
  Lunar.{h,c}          农历/节气/节假日换算
  fonts.{h,c}          u8g2 字体点阵数据（由 tools/build_fonts.py 生成，勿手改）
  u8g2_font.{h,c}      u8g2 字体运行时

html/                  Web Bluetooth 前端（GitHub Pages 部署，路径 html/**）
  index.html           主界面
  js/main.js           BLE 连接、命令封装、图像分块传输
  js/dithering.js      多种抖动算法
  js/paint.js crop.js  涂鸦 / 裁剪
  js/rle.js            RLE 压缩（与固件 rle_decompress_from 必须严格对应）
  v1.5/                旧版前端（只读参考，一般不动）

tools/
  ci_package.sh        CI/无 makehex 环境：生成 ota.zip / settings.hex / full.hex
  merge_hex.py         纯 Python 版 mergehex（Linux/CI 用）
  build_fonts.py       用 bin/bdfconv.exe 从 BDF 生成 GUI/fonts.c（需 Windows/ wine）
  make-ota-nrf*.bat    Windows 原始打包脚本（历史路径）
  priv.pem             DFU 签名私钥（**已入库，改动会导致老设备无法 OTA**）
  bootloader/          bl_nrf52811_xxaa_s112.hex
  bin/                 bdfconv.exe / mergehex.exe / nrfutil.exe（Windows 工具）

SDK/
  17.1.0_ddde560/      当前使用（nRF52811/52810）
  12.3.0_d7731ad/      仅 Keil 的 nRF51 工程使用，非 GCC 路径

Keil/                  Keil uVision 工程（上游主路径，Windows）
  EPD-nRF52.uvprojx    Makefile.nRF52 的源文件清单以此为准
  EPD-nRF51.uvprojx / DFU-*.uvprojx
docs/                  设备清单、开发说明、OTP LUT 波形、数据手册
Makefile               仅用于编译 Windows 模拟器（emulator.exe）
Makefile.nRF52         固件 GCC 构建（**主力构建入口**）
```

---

## 4. 构建与产物

### 4.1 固件（GCC，推荐 / CI 使用）

```bash
# 需要 arm-none-eabi-gcc 在 PATH 中，或设置 GNU_INSTALL_ROOT
make -f Makefile.nRF52            # -> _build/nrf52811_xxaa.hex + .bin + .out(map)
make -f Makefile.nRF52 clean
make -f Makefile.nRF52 flash      # nrfjprog，应用单独烧写
make -f Makefile.nRF52 flash_all  # SoftDevice + 应用
make -f Makefile.nRF52 erase
```

工具链固定为 **GCC 9-2020-q2**（CI 用 `carlosperate/arm-none-eabi-gcc-action@v1`）。
**不要用 Ubuntu apt 的 `gcc-arm-none-eabi`**（13+ 默认 `-fno-common`，链接这个老 SDK 会报
multiple definition）。详见 `build.yml` 顶部注释。

### 4.2 打包（OTA + 整包）

```bash
bash tools/ci_package.sh _build/nrf52811_xxaa.hex dist
# -> dist/nrf52811_xxaa-ota.zip     DFU/OTA 升级包（sd-req=0x126, app ver 0x1a）
# -> dist/nrf52811_xxaa-full.hex    SD + BL + App + Settings 整包（空片一次烧写）
```

依赖：`nrfutil==6.1.7`（必须 Python < 3.11）+ `python3`。Windows 上等价脚本为
`tools/make-ota-nrf52.bat`。

**对外只发布两个产物**：`*-full.hex`（新片烧写）与 `*-ota.zip`（已 bootloader 设备 OTA）。
`*-settings.hex` 与裸 `_build/*.hex` 只是中间产物，不要当作交付物。

### 4.3 Keil（上游主路径）

`Keil/EPD-nRF52.uvprojx`，建议 Keil 5.36 或更低。流程：全擦 → 切 `flash_softdevice` 只下载不编译
→ 切 `nRF52811_xxAA` 编译下载。改动 `Makefile.nRF52` 的源文件清单时，**必须同步 `uvprojx`**，
两边清单必须一致。

### 4.4 模拟器（Windows only）

```bash
make            # MSYS2 MINGW64 环境，产出 emulator.exe
```

---

## 5. 运行时架构

### 5.1 启动与主循环（`main.c`）

```
log_init → 读/清 RESETREAS → WDT 初始化 → timers → power_mgmt → ble_stack
→ scheduler → gap → gatt → services(EPD + DFU) → advertising → conn_params
→ 启动 1s 时钟定时器 → 开始广播
→ 若复位原因是看门狗(DOG)：强制 MODE_CALENDAR 全屏重绘；否则按当前时间重绘
→ for(;;) { app_sched_execute(); idle_state_handle(); }
```

- `clock_timer_timeout_handler` 每秒 `m_timestamp++`，并调 `ble_epd_on_timer()`。
- 刷新策略（`ble_epd_on_timer`）：`MODE_CALENDAR` 仅在 `timestamp % 86400 == 0`（零点）重绘；
  `MODE_CLOCK` 每分钟重绘；`force_update` 立即重绘。
- 看门狗通过 `app_feed_wdt()` 喂，**基于 `timestamp()` 限流，每 30 秒一次**。所以长时间阻塞
  （图像传输、整屏刷新）里要主动调用它（`EPD_service.c` 的 RLE 循环就是这么做的）。
- 广播超时（`on_adv_evt` → `BLE_ADV_EVT_IDLE`）：
  - `display_mode == MODE_PICTURE` → 直接 `sleep_mode_enter()`（System OFF）；
  - 否则挂上 `wakeup_pin` 电平检测（高电平唤醒），唤醒后重新广播。
- `m_resetreas & NRF_POWER_RESETREAS_DOG_MASK` 是「渲染超时被狗咬」的兜底路径，改刷新逻辑时别破坏。

### 5.2 BLE 服务与命令协议（`EPD_service.c`）

自定义 128-bit 基址 UUID（`BLE_UUID_EPD_SVC_BASE`，小端字节序数组），前端硬编码为
`62750001-d828-918d-fb46-b6c11c675aec`（Service）、`...0002...`（命令特征）、`...0003...`（版本特征）。
`html/js/main.js` 的 `requestDevice` 就用这个 Service UUID 做过滤，**改 UUID 会让已发布网页
搜不到设备，也会让已出厂设备失联**。

- Service `0x0001`；命令特征 `0x0002`（write / write_wo_resp / notify）；版本特征 `0x0003`
  （read，`APP_VERSION = 0x1a`）。

命令首字节即 opcode：

| Opcode | 名称 | 载荷 | 说明 |
|---|---|---|---|
| `0x00` | SET_PINS | mosi,sclk,cs,dc,rst,busy,bs[,en] | 写配置并重载 GPIO |
| `0x01` | INIT | [model_id] | `epd_init()`，随即 notify `mtu=.. rle=1` 和 `t=<ts>` |
| `0x02` | CLEAR | [refresh] | 切 PICTURE 模式并清屏 |
| `0x03` | SEND_COMMAND | cmd | 直通驱动 IC |
| `0x04` | SEND_DATA | data... | 直通驱动 IC |
| `0x05` | REFRESH | — | 切 PICTURE 模式并刷新 |
| `0x06` | SLEEP | — | 屏进入 sleep |
| `0x20` | SET_TIME | ts(4B, 大端) [,tz(1B,int8)] [,mode] | tz 默认 +8，写入后强制重绘 |
| `0x21` | SET_WEEK_START | 0..6 | 持久化 |
| `0x30` | WRITE_IMAGE | flags, data... | 见下 |
| `0x90` | SET_CONFIG | 原始 `epd_config_t` 字节 | 整包覆盖 |
| `0x91` | SYS_RESET | — | 重启 |
| `0x92` | SYS_SLEEP | — | System OFF |
| `0x99` | CFG_ERASE | — | 擦除配置 + 重启 |

**WRITE_IMAGE 的 flags 位**（`0x30`，v1.6 协议）：`bit0` 0=黑白面/1=彩色面，`bit1` 1=首块，
`bit2` 1=本块是 RLE 压缩数据。老前端用另一种 flags 编码（`0x0F/0x00` + `0x00/0xF0`），
`html/v1.5/` 与新 `js/main.js` 的行为差异不要随意「统一」。

**通知（notify）语义**：客户端写 CCCD 打开通知时，固件会立刻把整个 `epd_config_t` 原始结构体
（13 字节）发出去，前端用它判断是否需要重新下发配置。这是隐式契约，改结构体布局会同时影响前端。

### 5.3 RLE 编解码契约

固件 `rle_decompress_from()` 与前端 `js/rle.js` 是一对：

- `control & 0x80` → 重复段，长度 `(control & 0x7F) + 3`，后跟 1 字节值；
- 否则 → 字面量段，长度 `control + 1`，后跟该数量字节；
- 前端每块必须**以完整编码单元结尾**（`rleCompressMTU` 负责），否则固件会 `break` 丢弃半截；
- 固件每块解压到 255 字节的栈缓冲再 `write_ram`，**任一侧改动必须同步另一侧**。

### 5.4 屏幕驱动模型（`EPD_driver.h` / `UC81xx.c` / `SSD16xx.c`）

`epd_model_t` = `{id, color, drv, ic, width, height}`，`epd_driver_t` 是函数表
（init/clear/write_image/write_ram/refresh/sleep/read_temp/read_busy）。
`epd_init(id)` 在 `epd_models[]` 里线性查找，**找不到时回退 `epd_models[0]`**（静默降级，调试时注意）。

型号 ID 是**对外协议的一部分，已有值绝不能改**（前端、已出厂设备的配置都按这些数字索引）：

```
0x01 UC8176_420_BW     0x02 SSD1619_420_BWR   0x03 UC8176_420_BWR   0x04 SSD1619_420_BW
0x05 JD79668_420_BWRY  0x06 UC8179_750_BW      0x07 UC8179_750_BWR   0x08 UC8159_750_LOW_BW
0x09 UC8159_750_LOW_BWR 0x0a SSD1677_750_HD_BW 0x0b SSD1677_750_HD_BWR
0x0c JD79665_750_BWRY  0x0d JD79665_583_BWRY  0x0e UC8159_583_LOW_BWR
0x0f UC8159_583_LOW_BW 0x10 UC8179_583_BWR    0x11 UC8179_583_BW
```

### 5.5 GUI 分页渲染

`DrawGUI()` → `GFX_begin/begin_3c/begin_4c` → 循环 `{fillScreen; 绘制; GFX_nextPage(callback)}` → `GFX_end`。
`callback` 就是驱动的 `write_image`，所以**整页是分条带（page）边算边推给屏幕的**，不整屏缓存。

页高：`ph = (__HEAP_SIZE - 512) / (width / 8)`。即页高由堆大小和屏宽决定；改 `__HEAP_SIZE`
（`Makefile.nRF52` 里 8192，模拟器 Makefile 里 32768）会改变内存占用分布，不是随便调的旋钮。

**GUI 层的硬性约束：`GUI/` 下的代码不得依赖任何平台/芯片 API**，否则 Windows 模拟器编译不过，
也无法在 CI 上做纯逻辑校验。需要新数据就走 `gui_data_t` 传进来。

### 5.6 配置持久化

`epd_config_t`（13 字节，字段顺序即协议顺序）：`mosi, sclk, cs, dc, rst, busy, bs, model_id,
wakeup_pin, led_pin, en_pin, display_mode, week_start`。`0xFF` 表示「未配置」。

- 存储在 FDS：file `0x0000` / key `0x0001`；
- 全 `0xFF` 视为空 → 按芯片型号写默认值（`EPD_CFG_52810` / `EPD_CFG_52811`，靠
  `NRF_FICR->INFO.PART` 判断），然后写回；
- `FDS_ERR_NO_SPACE_IN_FLASH` 时通过 scheduler 异步触发 `fds_gc()`。

---

## 6. 改动食谱

### 新增一块屏（最常见）

1. `EPD/UC81xx.c`（或 `SSD16xx.c`）末尾加 `const epd_model_t epd_xxx = {新ID, COLOR_*, &epd_drv_*, DRV_IC_*, W, H};`
2. `EPD/EPD_driver.h` 的 `epd_model_id_t` **追加**新 ID（不要动已有值）；
3. `EPD/EPD_driver.c` 加 `extern` 并在 `epd_models[]` 里注册；
4. 若驱动 IC 是全新的，还要加 `epd_drv_ic_t` 枚举 + 新 `.c` 驱动 + 同步 `Makefile.nRF52` 的
   `SRC_FILES` 和 `Keil/EPD-nRF52.uvprojx`；
5. 前端 `html/js/main.js` 的驱动下拉框/画布尺寸表若需要同步更新。

### 新增一条 BLE 命令

1. `EPD/EPD_service.h` 的 `enum EPD_CMDS` 加 opcode（避开已用值）；
2. `EPD/EPD_service.c` 的 `epd_service_on_write()` 加 `case`，**注意入参长度校验**（现有代码风格
   是每个 case 先 `if (length < n) return;`）；
3. 涉及长时间阻塞时记得 `app_feed_wdt()`；
4. `html/js/main.js` 的 `EpdCmd` 与 `index.html` 加对应 UI。

### 新增字体

改 `tools/font.txt`（收集需要的中文字形）与 `tools/build_fonts.py` 的 `FONTS`，
在 Windows 下跑脚本重新生成 `GUI/fonts.c` / `fonts.h`。**`GUI/fonts.c` 是生成物，不要手改**，
也不要为了省事往 `font.txt` 里塞整本字典 —— Flash 只有 192K。

### 新增配置项

`epd_config_t` 加字段会改变 `EPD_CONFIG_SIZE` 与 notify 的 13 字节隐式契约。
做法：加在**结构体末尾**，同时更新前端解析逻辑；老设备上电后读到旧长度会用 `0xFF` 补齐
（`epd_config_read` 用 `MIN(sizeof, record_len)`），故新字段必须自己处理「0xFF = 未设置」。

---

## 7. 代码规范

- `.clang-format`：Google 基础，`ColumnLimit: 120`、`IndentWidth: 4`、不用 Tab。
  大段宏/常量表用 `// clang-format off` / `on` 包裹（`main.c` 开头就是范例）。
- 注释/日志沿用 Nordic 风格：`/**@brief ... */`，日志用 `NRF_LOG_*`；EPD 驱动内用 `EPD_DEBUG(...)`。
- 4 空格缩进，指针 `uint8_t* p` 形式的项目写法（保持与邻近代码一致，不要混用 `uint8_t *p`）。
- C 标准：`-std=c99`，`-Os -g3`，`-fshort-enums`（枚举宽度相关，加枚举时注意）。
- 不要引入 C++、不要引入浮点重运算（`-mfloat-abi=soft`，无 FPU）。
- 新文件要同时登记到 `Makefile.nRF52`（`SRC_FILES`）与 Keil 工程，否则两条构建路径会分叉。

---

## 8. 验证清单（改完必做）

没有单元测试。验证靠以下组合，按成本从低到高：

1. `grep`/阅读确认：新增 opcode、模型 ID、配置字段没与已有值冲突。
2. `python3 -m py_compile tools/*.py`；`python3 -I tools/merge_hex.py --print-range <hex>` 自测。
3. 前端：浏览器直接打开 `html/index.html`（无需服务器），确认 UI 与 dither 流程无 JS 报错。
4. GUI 排版：Windows 上 `make && ./emulator.exe`。
5. 固件：`make -f Makefile.nRF52`，**必须检查 `arm-none-eabi-size` 输出**，确认
   `text+data` 结束地址 < `0x29000`（留余量），以及 `.bss+heap+stack` 不越过 `0x20006000`。
6. 打包：`bash tools/ci_package.sh _build/nrf52811_xxaa.hex dist`，确认 `full.hex` 合并未报重叠。
7. 真机：`nrfjprog --chiperase` + 烧 `full.hex`（空片）；或通过 Web 前端 / nRF Connect 走 OTA
   （`*-ota.zip`）。RTT 看日志（RTTView / J-Link RTT Viewer）。

`build.yml` 只配了 `workflow_dispatch`（手动触发），不会在 push 时自动跑 —— 想验证就手动触发，
或临时加 `push` 触发后记得改回来。

---

## 9. 红线（不要做的事）

1. **不要改 `tools/priv.pem`**。私钥变了，已出厂设备的 bootloader 会拒绝新固件的 OTA 签名。
2. **不要改已有的 `epd_model_id_t` 数值**，也不要复用被删除的 ID。
3. **不要随意改 `APP_VERSION`（`0x1a`）语义**：它与 `ci_package.sh` 的 `FW_VER` 默认值、
   `sd-req/sd-id=0x126` 绑定；改版本号要考虑设备端 DFU 的版本比较。
4. **不要跨过 `0x29000`**（应用区上限），也不要动链接脚本里的 `ORIGIN` —— 它对齐的是
   S112 + bootloader 的固定布局。
5. **不要破坏 GUI 的平台无关性**（`GUI/` 里禁止出现 `nrf_*`、`windows.h` 等）。
6. **不要只改 `EPD_service.c` 的 RLE 而不改 `html/js/rle.js`**（反之亦然）。
7. **不要手改生成物**：`GUI/fonts.c`、`_build/`、`dist/`（后两者已在 `.gitignore`）。
8. **不要删除 `.workbuddy/`** 目录（项目记忆与配置）。
9. 修改 `EPD/`、`GUI/` 的公共头文件后，必须同时考虑 nRF51 路径（`#if defined(S112)` 分支）
   是否仍然成立 —— 代码里大量 `#if defined(S112)` / `#else` 双实现，别只改一半。

---

## 10. 快速定位表

| 我想… | 去哪 |
|---|---|
| 改日历/时钟排版 | `GUI/GUI.c`（`DrawCalendar` / `DrawClock` / `DrawMonthDays`） |
| 改农历/节气/节假日 | `GUI/Lunar.c` + `GUI/GUI.c` 的 `GetHoliday` / `GetFestival` |
| 改屏幕初始化时序 / LUT | `EPD/UC81xx.c`、`EPD/SSD16xx.c`，LUT 参考 `docs/README.md` |
| 改引脚映射默认值 | `EPD/EPD_service.c` 顶部 `EPD_CFG_52811/52810/DEFAULT` |
| 改 BLE 命令行为 | `EPD/EPD_service.c` 的 `epd_service_on_write` |
| 改广播名/间隔/超时 | `main.c` 顶部宏（`DEVICE_NAME`、`APP_ADV_*`） |
| 改睡眠/唤醒 | `main.c` 的 `on_adv_evt`、`setup_wakeup_pin`、`sleep_mode_enter` |
| 改连接参数/吞吐 | `main.c` 的 `MIN/MAX_CONN_INTERVAL`、`SDK/17.1.0_ddde560/sdk_config.h` 的 MTU |
| 改 Web 界面 | `html/index.html` + `html/js/main.js` |
| 改构建/打包 | `Makefile.nRF52`、`tools/ci_package.sh`、`.github/workflows/build.yml` |
| 查某块屏的引脚/型号 | `docs/devices.md` |
| 查 OTP LUT 波形 | `docs/README.md`、`docs/OTP/` |

---

## 11. 相关文档

- `README.md` — 项目概览、Web 界面、构建产物说明
- `docs/develop.md` — Keil 开发流程、外部晶振配置、模拟器
- `docs/devices.md` — 已适配价签型号与引脚配置
- `docs/README.md` — OTP LUT 波形提取与自定义
- `.github/workflows/build.yml` — 真实可用的 CI 构建参数（工具链版本、nrfutil 版本都写死在这）
