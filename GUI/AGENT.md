# GUI/ — 排版与绘图（平台无关层）

本目录只做一件事：给定「屏幕尺寸 + 颜色数 + 时间戳 + 少量传感器数据」，把整幅日历/时钟画出来。

**硬性约束：这里不允许出现任何平台或芯片 API**（`nrf_*`、`windows.h`、`app_error.h`…）。
原因有两个：`Makefile` 要能用 MSYS2/MinGW 在 Windows 上编出 `emulator.exe`；CI 要能在没有硬件
的情况下做纯逻辑检查。需要新的运行时数据，就走 `gui_data_t` 字段传进来，不要在 GUI 里采样。

全局约定见仓库根 `agent.md`。

---

## 1. 文件职责

| 文件 | 职责 | 备注 |
|---|---|---|
| `GUI.h` | `display_mode_t`（PICTURE/CALENDAR/CLOCK）、`gui_data_t`、`DrawGUI()` | **枚举数值会写进 FDS 配置，属于协议** |
| `GUI.c` | 节日表、节假日表、月历/时钟排版 | 改版式只动这里 |
| `Adafruit_GFX.h/c` | 自绘 GFX：分页缓冲、画线/圆/矩形、u8g2 文字 | 从 Adafruit GFX 移植并改造成分页 |
| `Lunar.h/c` | 农历换算、节气、干支、生肖、星期/时间工具 | 纯算法，无依赖 |
| `fonts.h/c` | u8g2 字体点阵（**生成物**） | 由 `tools/build_fonts.py` 产出，禁止手改 |
| `u8g2_font.h/c` | u8g2 字体运行时（UTF-8 解码 + 描字） | 上游代码，尽量不改 |

---

## 2. 分页渲染：为什么是这样

墨水屏不可能整屏缓存（192K Flash / 24K RAM，一块 800×480 三色屏整屏要 96KB）。做法是
**按条带（page）边算边推**：

```
DrawGUI()
 └ GFX_begin[_3c|_4c](w, h, ph)     // malloc 一次，确定页高
    GFX_firstPage()                  // 清页缓冲
    do {
        fillScreen(WHITE)            // 每页都从白底重画整幅内容
        DrawCalendar()/DrawClock()   // 只落在当前页可见区域
    } while (GFX_nextPage(cb))       // cb = 驱动 write_image(x,y,w,h)
    GFX_end()                        // free
```

关键点：

- **页高由堆决定**，不是自由参数：
  `ph = (__HEAP_SIZE - 512) / (width / 8)`（`GUI.c` 里 `DrawGUI` 第一行）。
  `__HEAP_SIZE` 在 `Makefile.nRF52` 是 8192、模拟器 `Makefile` 是 32768。
  改屏宽或改堆大小都会改变页数与内存峰值 —— 改之前先算一遍。
- **每页都重画全图**：`fillScreen` + 完整 `DrawCalendar`，不是「只画这一页」。所以排版代码
  不需要关心页边界，越界的绘制由 `GFX_drawPixel` 的边界检查丢弃。
- **两种颜色面的三种布局**（`GFX_begin*`）：

| 模式 | buffer 分配 | `color` 指针 | 每像素 | `page_height` |
|---|---|---|---|---|
| 单色 `GFX_begin` | `(w/8)*ph` | `NULL` | 1bpp | `ph` |
| 三色 `GFX_begin_3c` | `(w/8)*ph` 一次 | `buffer + (w/8)*(ph/2)` | 1bpp ×2 平面 | `ph/2` |
| 四色 `GFX_begin_4c` | `(w/8)*ph` 一次 | `= buffer`（哨兵） | **2bpp 打包** | `ph/2` |

  四色用 `gfx->color == gfx->buffer` 作为「4bpp/2bpp 模式」的哨兵（见 `fillScreen` 与 `drawPixel`），
  这不是笔误，改这个判断会静默画错。
- 回调签名 `buffer_callback(void* user_data, uint8_t* black, uint8_t* color, x, y, w, h)`，
  `user_data` 是 `epd_model_t*`。**页高可能不是 8 的倍数吗？** 是；驱动侧 `write_image` 用
  `wb=(w+7)/8` 做行对齐，所以 `ph` 任意值都能工作，但页高越小刷新次数越多。

---

## 3. 颜色与文字

- 颜色是 RGB565（`GFX_BLACK 0x0000`、`GFX_WHITE 0xFFFF`、`GFX_RED 0xF800`、`GFX_YELLOW 0xFFE0`…）。
  驱动并不理解 RGB：`fillScreen` 只看 `== GFX_WHITE` / `== GFX_RED`，4 色模式走 `color4()`
  做 RGB→4 色索引映射（黑0/白1/黄2/红3，绿蓝橙是近似）。
  **所以「三色屏想画灰色」= 画不出来**，只能靠抖动。
- 字体用 u8g2：`GFX_setFont(gfx, u8g2_font_wqy9_t_lunar)`。
  - `GFX_setFontMode(gfx, 0)` 不透明（背景刷成 `bg`），`1` 透明（用于叠在图形上）。
  - 定位靠 `GFX_setCursor` + `GFX_getFontAscent/Height`，**不是**靠固定行高。
  - `GFX_printf` 内部走 `vsnprintf`：先用 64 字节栈缓冲，超长才 `malloc`。所以格式化是完整的
    libc 语义，但**长字符串会临时吃堆**（与页缓冲抢同一个 `__HEAP_SIZE`）。
    注意 `GFX_printf(gfx, buf)` 这种把**变量当格式串**的写法（`DrawClock` 里有），
    内容若含 `%` 会被当格式符解析 —— 这是既有瑕疵，不是 bug 报告。
- 字号只有 4 个可用：`wqy9`/`wqy12`（中文，含节日与节气所需全部字形）、`helvB14`/`helvB18`
  （数字）。`tools/font.txt` 就是中文字形白名单 —— **加了新文案却没加字形，屏上是空白方块**，
  这是本项目最常见的「字没了」原因。

---

## 4. GUI.c 结构

```
festivals[]        公历节日（月/日/名）
festivals_lunar[]  农历节日（月/日/名）
holidays[]         放假/调休表（仅 HOLIDAY_YEAR 生效）
GetHoliday/GetFestival
DrawTimeSyncTip    未校时提示浮层（硬编码 2025-01 触发）
batt_cal/DrawBattery
GetWeekOfYear      mktime + strftime("%V")
DrawDateHeader     年/月 + 农历 + 干支生肖 + 周数 + 电量 + 设备名
DrawWeekHeader     星期条（周末底色红）
DrawMonthDays      月历网格（当前日用红圆、节日红字、休/班角标）
DrawCalendar       = Header + WeekHeader + MonthDays
Draw7Number/DrawTime/DrawClock   七段数码管时钟
DrawGUI            分页主循环
```

### 节假日表编码（每年必改）

```c
#define HOLIDAY_YEAR 2026
static const uint16_t holidays[] = { 0x0101, 0x1104, 0x0217, ... };
```

`0xWMMD`：`W` 是第 12~15 位，`1` = 调休上班（显示「班」，黑字），`0` = 放假（显示「休」，红字）；
`MM` = 月份，`DD` = 日。例：`0x1104` = 1 月 4 日上班，`0x0217` = 2 月 23 日放假。

> 年份写死在 `HOLIDAY_YEAR`，跨年不更新就**整年不显示休/班角标**（不会报错，只会「看起来正常」）。
> 国务院发次年安排后更新 `HOLIDAY_YEAR` + `holidays[]` 两处即可。

### 版式自适应

`large_layout(data)` = `height >= 400`。4.2"（300 高）走紧凑版，5.83"/7.5"（448/480/528）走大版。
所有坐标都是硬编码数值（`DrawCalendar` 的 38/44/84 等），**改一处要连带看两个尺寸档**，
最稳妥的做法是改完在模拟器里把 400×300 与 800×480 都跑一遍。

`DrawClock` 的 `cS = height / 45` 控制七段数字大小，`padding` 也是按 `large_layout` 分档。
七段数字的坐标计算是"聪明但难读"的一坨位运算（原作者 William Zaggle），改之前先读注释里的
宽高公式：`width = nD*(11*cS+2)-2*cS`，`height = 20*cS+4`。

---

## 5. Lunar.h API

```c
void LUNAR_SolarToLunar(struct Lunar_Date*, year, month, day);  // 公历→农历
uint8_t LUNAR_GetZodiac/GetStem/GetBranch(...);                 // 生肖 / 天干 / 地支
uint8_t GetJieQi(year, month, day, &JQdate);                    // 该月节气落在哪天
uint8_t GetJieQiStr(year, month, day, &day);                    // 节气索引 + 距今天数
void transformTime(uint32_t ts, tm_t*);                         // unix → devtm（本地时区已含在 ts 里）
uint32_t transformTimeStruct(tm_t*);
uint8_t get_first_day_week / get_last_day / thisMonthMaxDays;
```

字符串表：`Lunar_MonthString[13][7]`、`Lunar_DateString[31][7]`、`JieQiStr[24][7]`、
`Lunar_DayString[7][4]`（一~日）、干支/生肖表。这些表里的每个字都必须在 `tools/font.txt` 里。

`tm_t` 是本项目自定义结构（`tm_year` 从 1900 起算，`tm_mon` 0 起算），**不是** libc `tm`。
`GetWeekOfYear` 为了用 `strftime("%V")` 临时构造了 libc `tm`，两者别混用。

---

## 6. 已知瑕疵（改到附近时顺手修，别当新 bug 报）

1. `DrawClock` 里有 `GFX_printf(gfx, "离%");` —— 多了个 `%`，屏幕上是「离%小暑」。
2. `DrawTimeSyncTip` 的触发条件是 `2025-01`，时间早就过去了，这段是历史遗留。
3. `GetWeekOfYear` 用 `char buffer[3]` 承接 `%V`，`strftime` 会截断（48+周仍是两位，暂时安全），
   但 `atoi` 对截断字符串没有兜底。
4. `DrawMonthDays` 里 `bool weekend` 用的是**实际星期**，排布用的是 `displayWeek`（按 week_start
   偏移后）—— 两者是刻意分开的，别"统一"。

---

## 7. 修改与验证

| 想改 | 改哪里 | 怎么看效果 |
|---|---|---|
| 日历版式 | `DrawCalendar` 及各 `Draw*` 的坐标 | Windows 上 `make && ./emulator.exe` |
| 时钟版式 | `DrawClock` / `DrawTime` / `Draw7Number` | 同上，模拟器可切模式 |
| 节日/节气文案 | `festivals*[]` / `Lunar.c` 字符串表 | 检查 `tools/font.txt` 是否含新字 |
| 放假日历 | `HOLIDAY_YEAR` + `holidays[]` | 模拟器把时间调到对应日期 |
| 新显示模式 | `GUI.h` 的 `display_mode_t` + `DrawGUI` switch | **同时改前端下拉框与固件配置语义** |

验证准则：

- 模拟器（仅 Windows）：`make` 产出 `emulator.exe`，可切日历/时钟、黑白/三色、week_start。
- macOS/Linux 上没有模拟器。可做的替代：把 `GUI/` 单独编成宿主程序（只依赖 `Adafruit_GFX.c`
  `u8g2_font.c` `fonts.c` `Lunar.c` + 一个 `write_image` 存 PGM 的桩），能编过就说明没引入平台依赖。
- **任何改动后都要确认 `GUI/` 仍不依赖 `nrf_*`**：`grep -rn "nrf_\|windows.h" GUI/` 应为空。

---

## 8. 禁则

1. 不要手改 `fonts.c` / `fonts.h`（生成物），要改字形就改 `tools/font.txt` 再重跑脚本。
2. 不要在 `GUI/` 里引入平台头文件，也不要依赖 `printf`/`snprintf` 之外的 stdio 设施（本目录只允许
   `vsnprintf` 这类不拖大段 newlib 代码的函数）；Flash 只有 192K。
3. 不要用浮点（`-mfloat-abi=soft`，无 FPU）。现有代码里 `4.5 * cS` 这种是整型提升，
   别真的塞 `float`。
4. 不要增大 `gui_data_t.ssid[20]`：`sd_ble_gap_device_name_get` 用的是这个长度，
   设备名固定 `NRF_EPD_XXXX`。
5. 不要给 `display_mode_t` 重新编号（0/1/2 已写入设备配置）。
