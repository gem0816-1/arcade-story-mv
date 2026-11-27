# 从四项上传到成片

## 助手如何准备项目

用户只要发「制作8bit游戏像素风MV」。如果聊天里已有音频、歌词、图片或剧情，累计使用本项目资料。先按技能首页的四项清单补齐。以下路径、配置、脚本和制作工作都由助手处理。剧情若以文档上传，读取正文，将确认的剧情走向写入 `direction`。

建立一个**新项目目录**，保留原输入文件。用相对于项目配置的路径登记。参考图可多张，也可以一张图支持多个设计；实际查看每张图片后再写 prompt。下方是字段示例，角色描述、镜头和场景必须根据本次输入重新填写。示例文件名不对应任何内置素材。

```json
{
  "title":"本次歌名",
  "audio":"input/歌曲.m4a",
  "lyrics":"input/歌词.lrc",
  "references":[{"id":"person","path":"input/人物参考.png","role":"衣着与剪影"},{"id":"place","path":"input/环境参考.jpg","role":"地标与颜色"}],
  "direction":"填写用户给出的剧情走向。",
  "timing":"acoustic",
  "pixel_grid":"fine",
  "design":[
    {"id":"hero","kind":"character","refs":["person"],"prompt":"按人物参考重绘侧视全身站姿，保留可辨认的服饰特征。"},
    {"id":"walk","kind":"character","refs":["person"],"uses":["hero"],"cols":4,"prompt":"同一角色的四帧侧向行走，小人头顶与脚底对齐，每格留白。"},
    {"id":"place_a","kind":"scene","refs":["place"],"prompt":"按剧情生成同一地点的横版空景，并在画面下方留出步行地面。"}
  ],
  "shots":[
    {"at":0,"scene":"place_a","quest":"抵达","visual":"主角进入本次故事的第一个地点","fx":"stars","cast":[{"asset":"walk","x":80,"to_x":185,"foot":211,"height":54}]},
    {"at":2.6,"scene":"place_a","quest":"寻找线索","visual":"主角停步，抬眼望向地标","cast":[{"asset":"hero","x":185,"foot":211,"height":54}]}
  ],
  "ending":{"scene":"place_a","quest":"完成","visual":"角色留在故事终点，屏上出现片名","cast":[{"asset":"hero","x":190,"foot":211}]},
  "cover":{"scene":"place_a","cast":[{"asset":"hero","x":190,"foot":211}],"focus":0.5,"portrait":[[60,134,43]],"landscape":[[108,88,33]]}
}
```

每个 `design` 都须指向本项目至少一张上传图。`uses` 指向先前生成的母版，先生成并登记母版，再创作派生动作。美术任务 JSON 含实际用户图片路径。图片工具若只返回内联结果，先取得本地生成文件后再登记。应先按 imagegen 技能查看输入图，生成时真实传入原图及所需母版。生成失败时重试同一任务，保留已登记的其他素材。不要让用户另外画好素材再上传。登记时会核验原图和生成图的像素，更新参考图、剧情、提示词或上游母版会使受影响的素材登记失效。登记记录验证文件来源链和完整性；发型、服饰和场景是否匹配，要看预览图核对。

人物使用透明 PNG，可用 `cols`、`rows` 切同一动作的格图。多人接触动作宜单独生成一张透明双人动作图，引用两人的母版。车辆等遮挡可新建 `kind: foreground` 素材，在镜头中用 `foreground` 指定，渲染时覆盖下层人物。背景图可用多格逐帧空景，每格应 16:9。每拍 `cast` 可配多个角色，x 是脚底中心横坐标，foot 是地面高度，to_x、to_foot 是动作落点，height 为本机位小人像素高度，flip 用于翻转方向。站位的逻辑坐标为 480×270，原生绘制分辨率由 pixel_grid 决定。给躺、坐、驾驶动作单独指定高度及支点。气泡可设 `bubble` 和 `bubble_box`，要画在对应说话人头上。可选特效有 snow、rain、embers、stars。

`shots` 按用户剧情顺序编排，at 为秒。第一拍从 0 开始，最后一个起点早于最后一句唱完。所有镜头都省略 at 时，按句首和歌曲声场分配给候选节拍。主段较长时，助手应分配足够多的不同动作、场景和交换节奏，尽量每 2–3 秒发生明确变化。每次新歌从自己的剧情编写，不固定 79 拍或 115 拍。尾奏使用该项目的 ending，默认取本项目最后一镜。封面可指定单独生成的 scene 和 character。如果未指定 cover，选本项目第一个有人物的镜头。portrait／landscape 每个三元组表示在 120×160 或 192×108 的原生网格中「脚底中心 x、脚底 y、角色高度」。横版核心内容放在 x=10…181，竖版为独立重排构图。

## 运行

推荐 Python 3.12，PATH 上需要带 libx264 的 ffmpeg 和 ffprobe。包内只附有像素字库及其许可。Windows 没有可复用的环境时运行 `scripts/setup.ps1`；自动人声对齐加 `-Acoustic`。渲染依赖在 `scripts/requirements.txt`。MMS 首次运行会下载约 1.26 GB 的权重，之后使用缓存。可用与母带同起点的分离人声 `vocals` 做分析；封装始终读取 audio。音频探测与对齐取第一条音轨。

```powershell
$skill = Join-Path $env:USERPROFILE '.codex/skills/arcade-story-mv'
$run = Join-Path $skill 'scripts/run.py'
$py = Join-Path $env:LOCALAPPDATA 'arcade-story-mv/venv/Scripts/python.exe'
& $py $run start
& $py $run start --project '.\项目.json'
& $py $run brief --project '.\项目.json' --out '.\审查'
& $py $run register --project '.\项目.json' --asset hero --image '.\新生成\主角.png'
& $py $run register --project '.\项目.json' --asset walk --image '.\新生成\行走.png'
& $py $run register --project '.\项目.json' --asset place_a --image '.\新生成\空景.png'
& $py $run plan --project '.\项目.json' --out '.\审查'
& $py $run preview --start 0 --duration 15 --project '.\项目.json' --out '.\审查'
& $py $run render --project '.\项目.json' --out '.\交付-v1'
```

`start` 不生成作品，按已有资料提示缺项，素材齐全时可补充镜头偏好。默认启动聊天流程直接用自然语言。`brief` 输出项目美术任务；`register` 将原始生成母版、像素格和输入哈希保存在用户项目下的 `.arcade-art`。用 `plan` 出角色／场景图、节拍表、逐字表和每拍抽帧。在用户明确要求先审时等反馈。只需封面用 `covers`，所用图仍须属于该项目。

## 歌词、输出和复核

支持 UTF-8 普通 LRC、SRT、逐字增强 LRC 和已复核的 timing.json。普通 LRC 的主歌／拼音行若同一时间重复，经确认可设 `duplicate_policy: first`。`timing: acoustic` 用声学模型估计字点，`supplied` 读取增强 LRC 或 `alignment` 指向的已复核时间表，`draft` 用于初稿。增强 LRC 例子为 `[00:01.00]<00:01.00>启<00:01.30>程<00:02.00>`。人工校准可从输出 timing.json 改每行的 frames（30 fps，从 0 起）、end（不含）和 backing（副声部）。重唱、弱起或长尾音需要回听，像素抽检只验证字点表是否正确显示。

成片默认跟随整首音频，结尾片名固定。输出 1920×1080、30 fps，新项目默认从 960×540 最近邻放大 2 倍。像素颗粒、分镜机位和空间路线见 [像素大小与运镜](camera.md)。压缩音轨直接复制并比对音频包和解码结果，PCM 母带使用 MOV。遇到源格式不支持当前容器，应改用兼容的原音轨封装方案并复核，不得自行有损转码。交付按版本新建目录，避免把上次审查图混入新版本。草稿文件名含 draft。两张封面分别输出 1080×1440、1920×1080。checks-render.json 记录本次素材引用、逐字显示、抽帧差异、近静止时长和音频结果。若近静止超过 5 秒，回查对应分镜的角色动作、环境或通关界面。听审和美术审核应与自动检查分开报告。

