# 第三方许可文本模板

本目录保存第三方组件缺少随包 LICENSE 文件时使用的标准许可文本，以及 Android CameraX 内嵌 libyuv 的 BSD 声明。

- `MIT.txt`、`ISC.txt`、`0BSD.txt`、`BlueOak-1.0.0.txt`、`Unlicense.txt`、`BSD-3-Clause.txt` 来自 SPDX `license-list-data` 的对应标准文本（<https://github.com/spdx/license-list-data>）。
- `libyuv-BSD-3-Clause.txt` 为 libyuv 的 BSD-3-Clause 声明（Copyright 2011 The LibYUV Project Authors，取自 <https://github.com/lemenkov/libyuv> 的 `LICENSE`）；`androidx.camera:camera-core` 的 POM 声明同时包含 Apache-2.0 与 libyuv BSD 许可。
- Apache-2.0 完整文本直接使用仓库根目录的 `LICENSE`。

这些文本仅用于生成 `THIRD_PARTY_NOTICES.md` 及分发包内的第三方许可文件，不改变 Jstart 自身的 Apache-2.0 授权。
