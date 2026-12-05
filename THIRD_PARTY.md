# Model and backend attribution

MusicOCR uses **KobiMusic's Copista-28m** pretrained symbol detector and
**copisteria** evidence model, layout reader, and MusicXML writer. It does not
claim to have trained those models. The new code provides PDF/image input,
exercise regions, deskewing, explicit GPU selection and Turing compatibility,
model integrity checks, restart handling, structural validation, review reports,
and a small reproducible comparison.

- Code: https://github.com/kobimusic/copisteria
- Code revision: `2be4a9d88c15fd6b36fe7c97e0fa816f08804570` (1.3.4)
- Weights: https://huggingface.co/kobimusic/copista-28m
- Weight revision: `44464d11234a22ba23634ec8eb1e31e3b012021a`
- License: Apache-2.0, with upstream LICENSE and NOTICE preserved by setup.

The tensor preparation and detector decode in `src/musicocr/backend.py` adapt
KobiMusic's implementation. Changes: native bfloat16 support is checked by GPU
compute capability; older CUDA GPUs use float32. Device choice applies to both
detector and evidence model. Models are loaded once for the whole run.

Citation:

> KobiMusic (2026). copisteria: optical music recognition with a learned evidence
> model, version 1.3.4. https://github.com/kobimusic/copisteria

Other dependencies retain their own licenses. The user-supplied book is not
distributed in this repository. The example region file contains only exercise
titles and coordinates from the user's existing local conversion project.

## Optional LEGATO-2

- Code: https://github.com/guang-yng/legato, v2.0, commit
  `5dd07d9f494d63036c8bc77a3adefc79a2c27b8e` (MIT; `licenses/legato-code-LICENSE.md`).
- Weights: https://huggingface.co/guang-yang/legato-2, revision
  `b45b36b9ed254c62b771da5d0bfd463f8fa87113`.
- Transcriber: Llama 3.2 Community License; terms in
  `licenses/legato-LICENSE_LLAMA_3_2.txt`. Built with Llama. Copyright © Meta
  Platforms, Inc. All Rights Reserved. See `licenses/legato-NOTICE`.
- Segmenter and Ultralytics: AGPL-3.0, as stated by the model release.
- Upstream `utils/abc2xml.py`: GNU LGPL v3, Willem G. Vree and contributors.
  The adapter invokes the installed script; it is not copied here.

Optional setup retains upstream notices and downloads weights only after the
user's Hugging Face account has access. MusicOCR's source-code license does not
relicense these models or dependencies. Weights are not committed.

Citation: Guang Yang, Brian Siyuan Zheng, Victoria Ebert, Noah A. Smith (2026).
*LEGATO 2: Toward Multimodal Sheet Music Recognition and Understanding*. NeurIPS
2026. https://arxiv.org/abs/2607.05769
