"""RenderEvidence：把 AI 产物（scene.json）渲染成可核验的视觉证据。

定位：表现层/验收层，不是工程精确性的来源。
- 几何与语义的唯一真相始终是 scene.json / shapes.json。
- 本模块只做「把已有几何渲染出来 + 对渲染结果做视觉门禁」，
  使 WebGL 在沙箱里跑不起来时，视觉验收仍能给出可复算证据。
- 没有 Blender 时如实标 NOT_VERIFIED，不冒充通过。
"""
