# 外观识别的实际缺口与参照

2026-11-13，真实长片任务的 GLM 视觉观察将漏音测试远景中被耳模遮挡的耳夹误判为“入耳式无桥接”，也将部分结构误称下垂柄。仅增加裁切仍未消除错误，不能把这些输出当作型号真值。

主 Agent 从漫步者官方页面补入四张 600×600 产品图，只供 `inspect_frame` 外观对照，不用作成片镜头。下载来源、原始哈希和工程编号在 `validation/model-long-v0.15/product-reference/provenance.json`、`import-proof.json`。这属于监督时补充来源，并非模型自主上网、官方授权证明或旧剪辑决策导入。

- [X Clip](https://www.edifier.com/cn/product/product-877.html)
- [Comfo Clip Q2](https://www.edifier.com/cn/product/product-937.html)
- [LolliClip SE](https://www.edifier.com/cn/product/product-916.html)
- [Comfo Clip Ultra](https://www.edifier.com/cn/product/product-949.html)

插入后 r89→r91，原 113 个素材记录、161 段口播、22 段试听和镜头草案逐项保持不变。已有的错误识别结论需由模型根据新图重新核对并修正，不能因新增图就宣称已识别。

后续补入 10 张官方配色图，合计 14 张；出处与哈希在同目录的 `variant-provenance.json` 与 `variant-import-proof.json`。主 Agent 实际核对四张原片帧，指出紫色单只 X Clip 两端腔体、Q2 蓝色与 SE 薄荷绿混合摆放及 Ultra 点阵面板，GLM 再做对照修订。只能算有限帧监督纠错，不能称整片已逐帧识别或模型独立完成。

当前工具可使用原始图片做对照，尚无单独的“仅参考”资产类型。此次以说明与标签标记，验收时另核对全部 14 个编号未出现在成片镜头中；不能把标签描述为强制防护。
