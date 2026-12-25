# 本期三维制作工具

从本次视频工作目录运行。独立素材读取 plan.json 的画幅、秒数和 24 fps。医生演示按原片时码、剪辑说明与口播位置设计，带 editMode 的任务把独立动态片段交到 assets/ 并填写 shots，由工作台合成原片。只有旧画页工程沿用帧序列接口。不要覆盖医生原片或自行重做医生成片。

## 写实微距 · acne-press-20261221

先读本期指南，缺少外部参照时按指南用本期试帧核对动作与材质。用 Blender Cycles 自建本题场景，在后台建景脚本里调用下列方法。它只在当前进程设置渲染参数，保持相机、构图、时间线、分辨率尺寸和透明通道。构图和受力必须另做，按具体组织校准光色。先验证灰模、斜面和关键形变，再检查完整材质的相邻帧。

```python
from pathlib import Path
import sys, bpy
sys.path.insert(0, str(Path.cwd()))  # 从本次 video 目录启动 Blender
from atlas_kit.macro import apply_macro
print(apply_macro(bpy.context.scene))  # 可按需要增加 samples
```

macOS 首选 Cycles 的 Metal GPU。Windows 使用 Blender 5.2+，按可用设备选择 OptiX、CUDA、HIP 或 oneAPI。建景时无兼容显卡可按相同参数使用 CPU。若工程已指定 GPU 但环境缺少兼容设备，先处理设备问题再续渲。AgX 中高反差，曝光 +0.14，20 次固定采样、降噪与固定种子。示例焦距 98 mm、9 叶片，景深随推进调整。焦距、灯位、散射和对焦距离须按新场景尺度确定。保留 100% 正式渲染尺寸，如组织细线或景深有噪点则提高采样。独立片按本期规格输出，可参考 BT.709、H.264、CRF 15，无字无声。医生演示不把参考片调色应用于医生原片。

后面的独立 Metal 工具仅限 macOS，用于已有该管线的任务和适合体数据的专项镜头。使用 Cycles 的 Metal GPU 无需编写 scene.metal。

## 独立素材审片

在本期根目录用 `python3 -B atlas_kit/contact.py --out checks/contact-01` 一次生成全片逐帧摘要和审片拼图，可与准备审片记录并行。读 plan.json、output.mp4，需要本机 FFmpeg、ffprobe。每张从左到右再从上到下排连续 12 帧，从第 0 帧开始。summary.json 记录时间轴检查后的总帧数、不同画面数量及相邻重复帧的后一帧序号。重复帧要结合动作判断。已有目录保留，再跑时另取目录。

直接使用以上工具，避免为每期重写同样的检查脚本。继续用项目 review_video.py 复核高风险时刻的原尺寸相邻帧，按原速查看整片，检查医学表达、运动和无字要求。拼图不能代替动态审片。医生口播沿用原流程。

## 既有工程与专项体积渲染 · Metal

在本期编写 scene.metal 和 textures.json。这里提供两阶段渲染、环形缓冲及合成流程，宿主没有内置解剖形状、疾病或动画。按本期重建网格或距离场、光照、材质、动作与相机。需要体积时按本题的采样精度自备体数据和转换脚本。不得拿旧部位代替本期解剖。

- textures.json 是数组。每项依次为纹理槽、格式、宽、高、深、本地文件相对路径。例 `[[0,"r16f",256,256,128,"volume.sdf"]]`。支持 r16f、rgba16f 和 rgba8。二维深度填 1。无外部纹理时写 `[]`。不可占用 5 号槽。
- 计算核 trace 接收 `constant int4 &cfg [[buffer(0)]]`，四项为宽、高、从零起的帧号、每像素采样数。使用 `uint2 tid [[thread_position_in_grid]]`。相机按本期宽高比构图。向 `texture2d<float,access::write> shade [[texture(5)]]` 写入 RGBA16F 中间画面。可将景深信息放在第四通道。
- 计算核 optics 在第 0 号纹理读取中间画面，同样接收 cfg 和 tid。把调色、景深处理后的 RGBA8 写入 `device uchar4 *dst [[buffer(1)]]` 的 `tid.y*cfg.x+tid.x`。透明度填 255。禁止静帧推拉、拉伸和黑边。
- 先灰模，再渲高风险动作的相邻帧。一次选齐前后和多个关键时刻可用 `python3 -B atlas_kit/metal.py --samples 2 --frames 0 1 20 21 22 46 47 --png pilot-01`。连续范围可改用 --pilot 20 23。采样数按实际噪点与材质复核确定，不能为提速压低。若不满足要求，修订或回退到 Blender。
- 通过试样才跑整段。例 `python3 -B atlas_kit/metal.py --samples 2 --credit "本期真实素材署名"`。不用第三方素材时省略署名参数。输出 output.mp4。返修旧结果需要 --replace。要保留逐帧 PNG 或交给医生模板时改用 --png 新目录。程序采用 24 fps、x264 CRF 14 和 BT.709。执行失败时检查原因，受限按工作台流程申请本次执行。
- 继续用项目 review_video.py 解码抽查相邻帧和动态审片，检查所有变化、标点时刻、跳帧和无字要求。运行程序只验证技术参数。

## Blender 自包含工程

已有动画、材质、光照与相机时，优先用同一后台进程批量渲染。大场景建模、修改材质和试镜期间保持原有工作方式，灰模和低采样帧不可混入正片。对已打包、无脚本和外置依赖的单场景 Cycles 工程，可运行下例。尺寸、样本数和帧号按工程实际填写。示例使用 macOS 的默认安装路径，按实际安装位置替换可执行文件路径。Windows 请改用实际的 blender.exe 路径，用工作台自带的 Python 解释器执行其他 Python 脚本。

```
/Applications/Blender.app/Contents/MacOS/Blender -b --factory-startup --disable-autoexec scene.blend --python-exit-code 1 -P atlas_kit/blender_frames.py -- --final --size 1080x1920 --samples 20 --frames 1,36,72
```

检查正式质量关键帧后，去掉 --frames 和帧列表补齐全段。仅在进程退出码为 0 且 ATLAS_BATCH 报告 complete 为 true 时按工程帧区间封装。工程或帧校验发生变化时以本次有效输出为准。遇到 ATLAS_FALLBACK 改用完整的原工程流程。不能仅因同名图片存在就跳过渲染。输出序列仍要编码、核对和动态审片。

### 新医生任务的排队和返修

有 `video/atlas_kit/doctor.json` 时，从本次 `video` 目录启动上面的命令。四个包装模式共用同一套批处理。每个镜头把 `.blend` 放在本期独立子目录，例如 `assets/01/scene.blend`。使用本期工具副本。工作台管理会话和排队信息，不要自行填写或复制该文件。

1. 先按原流程做灰模和材质试渲。正式光色、动作、相机和采样确定后保存工程。一次用 `--frames` 选齐需要审查的正式质量帧，包括难点前后的相邻帧。看过画面再去掉选帧参数跑全段。整批保持一个 Blender 进程，保留 Cycles 场景数据。正式参数与已保存的工程一致，试帧和全段共用同一个渲染目录。
2. 正式选帧和全段都会等待其他重任务释放。等候时显示排队，开始后在 `video/cache/atlas-progress.json` 记录本批已核验、复用和新渲染的数量。剩余时间按已渲染帧估计，尚无有效耗时时留空。进度与预计剩余时间只对应这次调用。另在 `completed` 汇总本轮已完成各批的帧次、实渲与复用数、等待共享资源时间和执行时间。失败批次不计完成，切换制作会话后重新累计。收到 `ATLAS_WAIT` 时保留这个进程。排队和工作期间，工作台能通过本期 `atlas_kit/.atlas.lock` 识别正在运行的批次，避免断流后重复启动。正常结束或异常退出时系统释放占用，保留锁文件即可。
3. 返修或中断后用相同命令重试。程序逐张核对工程所在位置、工程内容、工具和渲染环境、正式规格、帧号、PNG 内容和回执。工程改过、渲染条件有变化、回执不匹配、图片缺失或损坏时，重新渲染受影响的帧。原文件夹里多余的历史帧不用于封装。以本期工程首帧、总帧数和实际帧率读取 `frames/f%04d.png`。修改场景后需要重新检查动作与画质。

### 自定义三维脚本

能把脚本制作的动作、驱动结果和材质完整烘焙到自包含工程，并确认与原脚本一致时，可按上面的流程复用正式帧。含运行时形变、模拟、外链、脚本依赖，或原流程需要特殊合成时，保留原渲染与验收方法。在有 `doctor.json` 的医生任务中，按下例给正式质量试帧和正式全段各包一次。请把 `render_and_check` 换成本期的真实渲染和校验函数。使用批处理时不要在内部再次申请同一渲染锁。

```python
from pathlib import Path
import sys
sys.path.insert(0, str(Path.cwd()))  # 本次 video
from atlas_kit.doctor_batch import doctor_batch

with doctor_batch(len(frames)) as batch:
    for frame in frames:
        render_and_check(frame)  # 成功返回，校验失败抛出异常
        batch.frame()
```

自定义方法负责按原质量渲染和验证。上例只提供排队和计数，异常时释放资源。无完整工程与依赖校验的自定义帧不自动复用。没有 `doctor.json` 的主题或脚本项目沿用原有方式。
