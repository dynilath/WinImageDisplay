# 图片显示与校准工具

一个基于 PyQt5 + QFluentWidgets 的图片查看与精确尺寸校准应用程序。

## 功能特性

### 图片窗口（可多开、独立于配置管理器）
- 📂 **打开图片**：支持 PNG/JPG/BMP/GIF/TIFF/WEBP，可拖放打开
- 🔍 **缩放与拖动**：滚轮以鼠标为中心缩放，左键拖动平移
- 🔄 **旋转**：左转/右转 90°，支持锁定旋转
-  **三项独立锁定**：缩放锁定、拖动锁定、旋转锁定，互不影响
- ⛶ **全屏模式**：F11 全屏，全屏时控制变为自动隐藏抽屉（鼠标靠近顶部显示）
- 🪟 **多窗口**：可同时打开多个图片窗口

### 校准向导（独立弹窗）
- 🎯 **分步引导**：4 步向导，每步有清晰操作提示
  - 第一步：在图片上画已知现实长度的线 + 输入现实长度
  - 第二步：用现实尺子量屏幕画线，然后缩放到两条线等长
  - 完成后图片按当前缩放显示时与现实 1:1 对应
- 📏 **实时对比**：第二步显示两条线长度差异，辅助精确调整

### 配置管理器（主窗口）
- 📁 **树状管理**：分组管理多套视图设置，支持任意层级嵌套
- ⚡ **快速恢复**：双击设置项即可在新窗口恢复（图片、缩放、位置、旋转、锁定、校准）
- 💾 **持久化**：设置自动保存到 `~/.image_display/settings.json`
- 🌗 **现代 UI**：Win11 Fluent Design 风格，明暗主题切换

## 快捷键

| 快捷键   | 功能                    |
| -------- | ----------------------- |
| `Ctrl+N` | 新建图片窗口            |
| `Ctrl+O` | 打开图片（图片窗口内）  |
| `Ctrl+K` | 校准向导（图片窗口内）  |
| `Ctrl+S` | 保存当前设置            |
| `F11`    | 全屏切换（图片窗口内）  |
| `Esc`    | 退出全屏 / 退出画线模式 |

## 安装与运行

```bash
pip install -r requirements.txt
python main.py
```

## 打包成独立应用程序

```bash
pyinstaller build.spec
```

产物在 `dist/ImageDisplay.exe`。

## 校准原理

1. **图片比例**：第一条线建立「图片像素 → 现实长度」
   - `mm_per_px = 现实长度 / 线的图片像素长度`
2. **缩放到等长**：第二条线画在屏幕上，调整缩放使两条线屏幕像素长度相等
   - 此时图片显示尺寸 = 现实物理尺寸
3. **屏幕 DPI**：由等长状态推算
   - `screen_ppmm = 线1屏幕像素 / 现实长度`
   - `screen_dpi = screen_ppmm × 25.4`

## 项目结构

```
image_display/
├── main.py                      # 程序入口
├── requirements.txt
├── build.spec                   # PyInstaller 打包配置
├── README.md
└── image_viewer/
    ├── __init__.py
    ├── main_window.py           # 配置管理器主窗口
    ├── image_window.py          # 独立图片窗口（多开、全屏、抽屉）
    ├── image_canvas.py          # 画布（显示/缩放/旋转/拖动/画线）
    ├── calibration_wizard.py    # 校准向导
    ├── settings_manager.py      # 设置数据模型与持久化
    └── settings_tree_widget.py  # 设置树 UI
```

## 技术栈

- Python 3.14
- PyQt5 5.15
- PyQt-Fluent-Widgets 1.x
- Pillow 12.x
- PyInstaller 6.x