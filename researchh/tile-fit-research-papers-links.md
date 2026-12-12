# Top 10 Research Papers for tile_fit

Single-image tile / flooring visualizer — floor, walls and countertop in correct perspective, with clean pixel-accurate edges.

Lead verdict: start with a high-resolution edge stage on top of the masks you already have, not a new segmenter. No single paper guarantees ~1px edges at 1200–1600px short side — that needs a system: coarse mask + 1024px refiner on local crops + a line snap for straight seams.

## Top 10

### 1. BiRefNet — Bilateral Reference for High-Resolution Dichotomous Image Segmentation
Peng Zheng, Dehong Gao, Deng-Ping Fan, Li Liu, Jorma Laaksonen, Wanli Ouyang, Nicu Sebe. CAAI Artificial Intelligence Research, 2024.
- Paper: https://arxiv.org/abs/2401.03407
- Code: https://github.com/ZhengPeng7/BiRefNet
- Best for: ragged floor/wall/countertop edges, 76% / 63% of outlines within 3px, nothing seeing full resolution. 1024px-native, HR variant 2048px. Swin-T 39 MB, Swin-L 215 MB.

### 2. HQ-SAM / HQ-SAM 2 — Segment Anything in High Quality
Lei Ke, Mingqiao Ye, Martin Danelljan, Yifan Liu, Yu-Wing Tai, Chi-Keung Tang, Fisher Yu. NeurIPS 2023.
- Paper: https://arxiv.org/abs/2306.01567
- Code: https://github.com/SysCV/SAM-HQ
- HQ-SAM 2: https://github.com/syscv/sam-hq/blob/HEAD/sam-hq2/README.md
- Best for: halo / rim around objects, coarse SAM 2.1 256x256 logits. Drop-in upgrade to SAM 2.1 already in the pipeline, under 0.5% extra parameters.

### 3. Depth Pro — Sharp Monocular Metric Depth in Less Than a Second
Aleksei Bochkovskii, Amaël Delaunoy, Hugo Germain, Marcel Santos, Yichao Zhou, Stephan R. Richter, Vladlen Koltun (Apple). ICLR 2025.
- Paper: https://arxiv.org/abs/2410.02073
- Code: https://github.com/apple/ml-depth-pro
- Weights: https://huggingface.co/apple/DepthPro-hf
- Best for: sharp wall-floor creases, plane fitting, focal-length estimation. 1536x1536 output in 0.3s on V100.
- Licence warning: research-only — use as an offline benchmark, do not ship in a commercial product unless legal clears it.

### 4. SAM 3 — Segment Anything with Concepts
Nicolas Carion, Laura Gustafson, Yuan-Ting Hu, Shoubhik Debnath, Ronghang Hu, et al. (Meta). arXiv 2025.
- Paper: https://arxiv.org/abs/2511.16719
- Code: https://github.com/facebookresearch/sam3/blob/main/README.md
- Project: https://ai.meta.com/sam3
- Best for: finding "skirting board" / "baseboard" and "bare concrete countertop" by text prompt, including slabs a closed-set segmenter misses. 848M parameters — use offline as an auto-labeller, not resident on a 6GB laptop.

### 5. PlaneRecTR — Unified Query Learning for 3D Plane Recovery from a Single View
Jingjia Shi, Shuaifeng Zhi, Kai Xu. ICCV 2023.
- Paper: https://arxiv.org/abs/2307.13756
- Code: https://github.com/SJingjia/PlaneRecTR
- Best for: floor, each wall and countertop as separate planes with their own normal/offset, so the seam is the intersection of two planes. Masks still need refining for pixel-accurate edges.

### 6. Layout Anything — One Transformer for Universal Room Layout Estimation
Md Sohag Mia, Muhammad Abdullah Adnan. WACV 2026.
- Paper: https://arxiv.org/abs/2512.02952
- WACV PDF: https://openaccess.thecvf.com/content/WACV2026/papers/Mia_Layout_Anything_One_Transformer_for_Universal_Room_Layout_Estimation_WACV_2026_paper.pdf
- Best for: wall-floor boundary as a first-class layout output, not a by-product of two masks. Built on OneFormer, already in the pipeline.
- Note: no code / pretrained weights found — blueprint / reimplementation only.

### 7. RGB↔X — Image Decomposition and Synthesis Using Material- and Lighting-Aware Diffusion Models
Zheng Zeng, Valentin Deschaintre, Iliyan Georgiev, Yannick Hold-Geoffroy, Yiwei Hu, Fujun Luan, Ling-Qi Yan, Miloš Hašan. ACM SIGGRAPH 2024.
- Paper: https://arxiv.org/abs/2405.00666
- Code: https://github.com/zheng95z/rgbx
- Project: https://zheng95z.github.io/publications/rgbx24.html
- Best for: relighting / material replacement — swap albedo/roughness/metallicity on the tiled region, keep the room's lighting, re-render. Diffusion-based, can hallucinate geometry, so use for appearance only, never as the warping stage.

### 8. Matting Anything (MAM) — Matting Anything
Jiachen Li, Jitesh Jain, Humphrey Shi. CVPR Workshops 2024.
- Paper: https://arxiv.org/abs/2306.05399
- Code: https://github.com/SHI-Labs/Matting-Anything
- Best for: the 1.5–2.5px halo/rim around objects. Turns a SAM mask into a per-pixel alpha matte with only a 2.7M trainable head on frozen SAM — trimap-free.

### 9. SAMRefiner — Taming Segment Anything Model for Universal Mask Refinement
Yuqi Lin, Hengjia Li, Wenqi Shao, Zheng Yang, Jun Zhao, Xiaofei He, Ping Luo, Kaipeng Zhang. ICLR 2025.
- Paper: https://arxiv.org/abs/2502.06756
- Code: https://github.com/linyq2117/SAMRefiner
- Best for: refining coarse OneFormer masks using SAM already in the pipeline. No new weights — cheapest trial in the list.

### 10. Marigold: Affordable Adaptation of Diffusion-Based Image Generators for Image Analysis
Bingxin Ke, Kevin Qu, Tianfu Wang, Nando Metzger, Shengyu Huang, Bo Li, Anton Obukhov, Konrad Schindler. arXiv 2025.
- Paper: https://arxiv.org/abs/2505.09358
- Weights — Appearance: https://huggingface.co/prs-eth/marigold-iid-appearance-v1-1
- Weights — Lighting: https://huggingface.co/prs-eth/marigold-iid-lighting-v1-1
- Best for: upgrade to the Marigold IID lighting already in use — 1–4 steps, albedo + shading for relighting the tile. Decomposition only, does not help edge accuracy.

## Honourable mentions

- SAM2Refiner — Paper: https://arxiv.org/abs/2502.09660 — paper-best fine-grained masks, but no code found.
- DeepLSD — Paper: https://arxiv.org/abs/2212.07766 — Code: https://github.com/cvg/DeepLSD — sub-pixel line segments to snap straight seams.
- Depth Anything 3 — Paper: https://arxiv.org/html/2511.10647v1 — commercial-licence metric depth fallback if Depth Pro's licence blocks shipping.
- Zhi et al. 2022, floor material replacement — Paper: https://doi.org/10.1145/3528223.3530148 — Project: http://www.cs.cmu.edu/~ILIM/projects/AA/ZindDecomp/ — panorama-only, empty rooms, read for the decomposition design.
- SegRefiner — Paper: https://arxiv.org/abs/2312.12425 — Code: https://github.com/MengyuWang826/SegRefiner — diffusion mask refiner, fragile out-of-distribution.

## Also worth watching

- BiRefNet-V2 — Paper: https://arxiv.org/abs/2611.11272 — announced Nov 2026, code/weights were not downloadable when checked — do not switch yet.

## Correction worth knowing

ADE20K's 150-class list has no baseboard, but the full 847-class list does contain `baseboard, mopboard, skirting board`. The skirting flaw is a 150-class fold artefact, not a missing class. `countertop` is in the 150-class list — missing countertops are a detection problem, not a missing class.
