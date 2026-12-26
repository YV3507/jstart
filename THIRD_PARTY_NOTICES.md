# 第三方软件与许可声明

本文件由 `scripts/generate_third_party_notices.py` 自动生成，请勿手工编辑。
Jstart 自有代码、文档和品牌素材按仓库根目录 [LICENSE](LICENSE) 的 Apache License 2.0 授权；
第三方组件的完整许可文本随对应的 Web 构建产物和 Android 包一起分发。

## 分发位置

| 分发范围 | 完整许可文本 | 组件数 |
|---|---|---:|
| 桌面 WebUI（webui-frontend） | [webui-frontend/public/third-party-licenses.txt](webui-frontend/public/third-party-licenses.txt) | 140 |
| 移动端 Web UI（webui-mobile） | [webui-mobile/public/third-party-licenses.txt](webui-mobile/public/third-party-licenses.txt) | 167 |
| Android 原生库 | [webui-mobile/android/app/src/main/assets/third-party-licenses-android.txt](webui-mobile/android/app/src/main/assets/third-party-licenses-android.txt) | 59 |

构建后，桌面端文件位于 `webui-frontend/dist/third-party-licenses.txt`；移动端 Web 文件位于 Android APK 的 `assets/public/third-party-licenses.txt`；Android 原生文件位于 `assets/third-party-licenses-android.txt`。
两个 Web 构建还会包含根目录 `LICENSE` 与 `NOTICE` 的副本。

## 桌面 WebUI（webui-frontend）（140 个）

| 组件 | 版本 | 许可证 |
|---|---|---|
| @ant-design/colors | 8.0.1 | MIT |
| @ant-design/cssinjs | 2.1.2 | MIT |
| @ant-design/cssinjs-utils | 2.1.2 | MIT |
| @ant-design/fast-color | 3.0.1 | MIT |
| @ant-design/icons | 6.1.1 | MIT |
| @ant-design/icons-svg | 4.4.2 | MIT |
| @ant-design/react-slick | 2.0.0 | MIT |
| @babel/runtime | 7.29.2 | MIT |
| @codemirror/autocomplete | 6.20.3 | MIT |
| @codemirror/commands | 6.10.4 | MIT |
| @codemirror/lang-css | 6.3.1 | MIT |
| @codemirror/lang-html | 6.4.12 | MIT |
| @codemirror/lang-javascript | 6.2.5 | MIT |
| @codemirror/lang-json | 6.0.2 | MIT |
| @codemirror/lang-markdown | 6.5.2 | MIT |
| @codemirror/lang-python | 6.2.1 | MIT |
| @codemirror/lang-yaml | 6.1.3 | MIT |
| @codemirror/language | 6.12.4 | MIT |
| @codemirror/lint | 6.9.7 | MIT |
| @codemirror/search | 6.7.1 | MIT |
| @codemirror/state | 6.7.1 | MIT |
| @codemirror/theme-one-dark | 6.1.3 | MIT |
| @codemirror/view | 6.43.8 | MIT |
| @emotion/hash | 0.8.0 | MIT |
| @emotion/unitless | 0.7.5 | MIT |
| @lezer/common | 1.5.2 | MIT |
| @lezer/css | 1.3.6 | MIT |
| @lezer/highlight | 1.2.3 | MIT |
| @lezer/html | 1.3.13 | MIT |
| @lezer/javascript | 1.5.4 | MIT |
| @lezer/json | 1.0.3 | MIT |
| @lezer/lr | 1.4.10 | MIT |
| @lezer/markdown | 1.7.2 | MIT |
| @lezer/python | 1.1.19 | MIT |
| @lezer/yaml | 1.0.4 | MIT |
| @marijn/find-cluster-break | 1.0.3 | MIT |
| @rc-component/async-validator | 5.1.0 | MIT |
| @rc-component/cascader | 1.14.0 | MIT |
| @rc-component/checkbox | 2.0.0 | MIT |
| @rc-component/collapse | 1.2.0 | MIT |
| @rc-component/color-picker | 3.1.1 | MIT |
| @rc-component/context | 2.0.1 | MIT |
| @rc-component/dialog | 1.8.4 | MIT |
| @rc-component/drawer | 1.4.2 | MIT |
| @rc-component/dropdown | 1.0.2 | MIT |
| @rc-component/form | 1.8.0 | MIT |
| @rc-component/image | 1.8.0 | MIT |
| @rc-component/input | 1.1.2 | MIT |
| @rc-component/input-number | 1.6.2 | MIT |
| @rc-component/mentions | 1.6.0 | MIT |
| @rc-component/menu | 1.2.0 | MIT |
| @rc-component/mini-decimal | 1.1.3 | MIT |
| @rc-component/motion | 1.3.2 | MIT |
| @rc-component/mutate-observer | 2.0.1 | MIT |
| @rc-component/notification | 1.2.0 | MIT |
| @rc-component/overflow | 1.0.0 | MIT |
| @rc-component/pagination | 1.2.0 | MIT |
| @rc-component/picker | 1.9.1 | MIT |
| @rc-component/portal | 2.2.0 | MIT |
| @rc-component/progress | 1.0.2 | MIT |
| @rc-component/qrcode | 1.1.1 | MIT |
| @rc-component/rate | 1.0.1 | MIT |
| @rc-component/resize-observer | 1.1.2 | MIT |
| @rc-component/segmented | 1.3.0 | MIT |
| @rc-component/select | 1.6.15 | MIT |
| @rc-component/slider | 1.0.1 | MIT |
| @rc-component/steps | 1.2.2 | MIT |
| @rc-component/switch | 1.0.3 | MIT |
| @rc-component/table | 1.9.1 | MIT |
| @rc-component/tabs | 1.7.0 | MIT |
| @rc-component/textarea | 1.1.2 | MIT |
| @rc-component/tooltip | 1.4.0 | MIT |
| @rc-component/tour | 2.3.0 | MIT |
| @rc-component/tree | 1.2.4 | MIT |
| @rc-component/tree-select | 1.8.0 | MIT |
| @rc-component/trigger | 3.9.0 | MIT |
| @rc-component/upload | 1.1.0 | MIT |
| @rc-component/util | 1.10.0 | MIT |
| @rc-component/virtual-list | 1.0.2 | MIT |
| @types/react | 19.2.14 | MIT |
| @uiw/codemirror-extensions-basic-setup | 4.25.11 | MIT |
| @uiw/react-codemirror | 4.25.11 | MIT |
| @xterm/addon-fit | 0.11.0 | MIT |
| @xterm/xterm | 6.0.0 | MIT |
| agent-base | 6.0.2 | MIT |
| antd | 6.3.5 | MIT |
| asynckit | 0.4.0 | MIT |
| axios | 1.22.0 | MIT |
| call-bind-apply-helpers | 1.0.2 | MIT |
| clsx | 2.1.1 | MIT |
| codemirror | 6.0.2 | MIT |
| combined-stream | 1.0.8 | MIT |
| compute-scroll-into-view | 3.1.1 | MIT |
| cookie | 1.1.1 | MIT |
| crelt | 1.0.7 | MIT |
| csstype | 3.2.3 | MIT |
| dayjs | 1.11.20 | MIT |
| debug | 4.4.3 | MIT |
| delayed-stream | 1.0.0 | MIT |
| dunder-proto | 1.0.1 | MIT |
| es-define-property | 1.0.1 | MIT |
| es-errors | 1.3.0 | MIT |
| es-object-atoms | 1.1.2 | MIT |
| es-set-tostringtag | 2.1.0 | MIT |
| follow-redirects | 1.16.3 | MIT |
| form-data | 4.0.7 | MIT |
| framer-motion | 13.0.0 | MIT |
| function-bind | 1.1.2 | MIT |
| get-intrinsic | 1.3.0 | MIT |
| get-proto | 1.0.1 | MIT |
| gopd | 1.2.0 | MIT |
| has-symbols | 1.1.0 | MIT |
| has-tostringtag | 1.0.2 | MIT |
| hasown | 2.0.4 | MIT |
| https-proxy-agent | 5.0.1 | MIT |
| is-mobile | 5.0.0 | MIT |
| json2mq | 0.2.0 | MIT |
| math-intrinsics | 1.1.0 | MIT |
| mime-db | 1.52.0 | MIT |
| mime-types | 2.1.35 | MIT |
| motion | 13.0.0 | MIT |
| motion-dom | 13.0.0 | MIT |
| motion-utils | 13.0.0 | MIT |
| ms | 2.1.3 | MIT |
| qrcode.react | 4.2.0 | ISC |
| react | 19.2.4 | MIT |
| react-dom | 19.2.4 | MIT |
| react-error-boundary | 6.1.2 | MIT |
| react-is | 18.3.1 | MIT |
| react-router | 7.18.8 | MIT |
| react-router-dom | 7.18.8 | MIT |
| scheduler | 0.27.0 | MIT |
| scroll-into-view-if-needed | 3.1.0 | MIT |
| set-cookie-parser | 2.7.3 | MIT |
| string-convert | 0.2.1 | MIT |
| style-mod | 4.1.3 | MIT |
| stylis | 4.3.6 | MIT |
| throttle-debounce | 5.0.2 | MIT |
| tslib | 2.8.1 | 0BSD |
| w3c-keyname | 2.2.8 | MIT |

## 移动端 Web UI（webui-mobile）（167 个）

| 组件 | 版本 | 许可证 |
|---|---|---|
| @babel/runtime | 7.29.7 | MIT |
| @capacitor/android | 8.5.1 | MIT |
| @capacitor/app | 8.1.1 | MIT |
| @capacitor/cli | 8.7.2 | MIT |
| @capacitor/core | 8.5.0 | MIT |
| @floating-ui/core | 1.8.0 | MIT |
| @floating-ui/dom | 1.8.0 | MIT |
| @floating-ui/utils | 0.2.12 | MIT |
| @ionic/cli-framework-output | 2.2.8 | MIT |
| @ionic/utils-array | 2.1.6 | MIT |
| @ionic/utils-fs | 3.1.7 | MIT |
| @ionic/utils-object | 2.1.6 | MIT |
| @ionic/utils-process | 2.1.12 | MIT |
| @ionic/utils-stream | 3.1.7 | MIT |
| @ionic/utils-subprocess | 3.0.1 | MIT |
| @ionic/utils-terminal | 2.3.5 | MIT |
| @isaacs/nonrecursive-glob-match | 1.1.13 | BlueOak-1.0.0 |
| @rc-component/mini-decimal | 1.1.4 | MIT |
| @react-spring/animated | 9.6.1 | MIT |
| @react-spring/core | 9.6.1 | MIT |
| @react-spring/rafz | 9.6.1 | MIT |
| @react-spring/shared | 9.6.1 | MIT |
| @react-spring/types | 9.6.1 | MIT |
| @react-spring/web | 9.6.1 | MIT |
| @types/fs-extra | 8.1.5 | MIT |
| @types/js-cookie | 3.0.6 | MIT |
| @types/node | 24.13.3 | MIT |
| @types/react | 19.2.18 | MIT |
| @types/slice-ansi | 4.0.0 | MIT |
| @use-gesture/core | 10.3.0 | MIT |
| @use-gesture/react | 10.3.0 | MIT |
| @xmldom/xmldom | 0.9.12 | MIT |
| agent-base | 6.0.2 | MIT |
| ahooks | 3.9.7 | MIT |
| amfe-flexible | 2.2.1 | MIT |
| ansi-regex | 5.0.1 | MIT |
| ansi-styles | 4.3.0 | MIT |
| antd-mobile | 5.42.3 | MIT |
| antd-mobile-icons | 0.3.0 | MIT |
| antd-mobile-v5-count | 1.0.1 | MIT |
| astral-regex | 2.0.0 | MIT |
| async-validator | 4.2.5 | MIT |
| asynckit | 0.4.0 | MIT |
| at-least-node | 1.0.0 | ISC |
| axios | 1.22.0 | MIT |
| balanced-match | 4.0.4 | MIT |
| base64-js | 1.5.1 | MIT |
| big-integer | 1.6.52 | Unlicense |
| bplist-creator | 0.1.0 | MIT |
| bplist-parser | 0.3.1 | MIT |
| bplist-parser | 0.3.2 | MIT |
| brace-expansion | 5.1.6 | MIT |
| buffer-crc32 | 0.2.13 | MIT |
| call-bind-apply-helpers | 1.0.2 | MIT |
| classnames | 2.5.1 | MIT |
| color-convert | 2.0.1 | MIT |
| color-name | 1.1.4 | MIT |
| combined-stream | 1.0.8 | MIT |
| commander | 12.1.0 | MIT |
| cookie | 1.1.1 | MIT |
| cross-spawn | 7.1.2 | MIT |
| csstype | 3.2.3 | MIT |
| dayjs | 1.11.21 | MIT |
| debug | 4.4.3 | MIT |
| deepmerge | 4.3.1 | MIT |
| define-lazy-prop | 2.0.0 | MIT |
| delayed-stream | 1.0.0 | MIT |
| dunder-proto | 1.0.1 | MIT |
| elementtree | 0.1.7 | Apache-2.0 |
| emoji-regex | 8.0.0 | MIT |
| env-paths | 2.2.1 | MIT |
| es-define-property | 1.0.1 | MIT |
| es-errors | 1.3.0 | MIT |
| es-object-atoms | 1.1.2 | MIT |
| es-set-tostringtag | 2.1.0 | MIT |
| fd-slicer | 1.1.0 | MIT |
| follow-redirects | 1.16.3 | MIT |
| form-data | 4.0.6 | MIT |
| fs-extra | 11.4.0 | MIT |
| fs-extra | 9.1.0 | MIT |
| function-bind | 1.1.2 | MIT |
| get-intrinsic | 1.3.0 | MIT |
| get-proto | 1.0.1 | MIT |
| glob | 15.0.15 | BlueOak-1.0.0 |
| gopd | 1.2.0 | MIT |
| graceful-fs | 4.2.11 | ISC |
| has-symbols | 1.1.0 | MIT |
| has-tostringtag | 1.0.2 | MIT |
| hasown | 2.0.4 | MIT |
| https-proxy-agent | 5.0.1 | MIT |
| inherits | 2.0.4 | ISC |
| ini | 4.1.3 | ISC |
| intersection-observer | 0.12.2 | Apache-2.0 |
| is-docker | 2.2.1 | MIT |
| is-fullwidth-code-point | 3.0.0 | MIT |
| is-wsl | 2.2.0 | MIT |
| isexe | 2.0.0 | ISC |
| js-cookie | 3.0.8 | MIT |
| jsonfile | 6.2.1 | MIT |
| jsqr | 1.4.0 | Apache-2.0 |
| kleur | 3.0.3 | MIT |
| kleur | 4.1.5 | MIT |
| lodash | 4.18.1 | MIT |
| math-intrinsics | 1.1.0 | MIT |
| mime-db | 1.52.0 | MIT |
| mime-types | 2.1.35 | MIT |
| minimatch | 11.0.27 | BlueOak-1.0.0 |
| ms | 2.1.3 | MIT |
| nano-memoize | 3.0.16 | MIT |
| native-run | 2.1.0 | MIT |
| open | 8.4.2 | MIT |
| package-json-from-dist | 1.0.1 | BlueOak-1.0.0 |
| path-key | 3.1.1 | MIT |
| path-scurry | 4.1.6 | BlueOak-1.0.0 |
| pend | 1.2.0 | MIT |
| plist | 3.1.1 | MIT |
| prompts | 2.4.2 | MIT |
| qrcode.react | 4.2.0 | ISC |
| rc-field-form | 1.44.0 | MIT |
| rc-motion | 2.9.5 | MIT |
| rc-segmented | 2.4.1 | MIT |
| rc-util | 5.44.4 | MIT |
| react | 19.2.8 | MIT |
| react-dom | 19.2.8 | MIT |
| react-error-boundary | 6.1.2 | MIT |
| react-fast-compare | 3.2.2 | MIT |
| react-is | 18.3.1 | MIT |
| react-router | 7.18.8 | MIT |
| react-router-dom | 7.18.8 | MIT |
| readable-stream | 3.6.2 | MIT |
| resize-observer-polyfill | 1.5.1 | MIT |
| rimraf | 6.1.6 | BlueOak-1.0.0 |
| runes2 | 1.1.4 | MIT |
| safe-buffer | 5.2.1 | MIT |
| sax | 1.1.4 | ISC |
| scheduler | 0.27.0 | MIT |
| screenfull | 5.2.0 | MIT |
| semver | 7.8.6 | ISC |
| set-cookie-parser | 2.7.3 | MIT |
| shebang-command | 2.0.0 | MIT |
| shebang-regex | 3.0.0 | MIT |
| signal-exit | 3.0.7 | ISC |
| simple-plist | 1.3.1 | MIT |
| sisteransi | 1.0.5 | MIT |
| slice-ansi | 4.0.0 | MIT |
| split2 | 4.2.0 | ISC |
| staged-components | 1.1.3 | MIT |
| stream-buffers | 2.2.0 | Unlicense |
| string-width | 4.2.3 | MIT |
| string_decoder | 1.4.0 | MIT |
| strip-ansi | 6.0.1 | MIT |
| tar | 8.2.1 | BlueOak-1.0.0 |
| through2 | 4.0.2 | MIT |
| tree-kill | 1.2.2 | MIT |
| tslib | 2.8.1 | 0BSD |
| undici-types | 7.18.2 | MIT |
| universalify | 2.0.1 | MIT |
| untildify | 4.0.0 | MIT |
| use-sync-external-store | 1.6.0 | MIT |
| util-deprecate | 1.0.2 | MIT |
| which | 2.0.2 | ISC |
| wrap-ansi | 7.0.0 | MIT |
| xcode | 4.0.0 | Apache-2.0 |
| xml2js | 0.6.2 | MIT |
| xmlbuilder | 11.0.1 | MIT |
| xmlbuilder | 15.1.1 | MIT |
| yauzl | 2.10.0 | MIT |

## Android 原生依赖（59 个）

| Maven 坐标 | 版本 | 许可证 |
|---|---|---|
| androidx.activity:activity | 1.11.0 | Apache-2.0 |
| androidx.annotation:annotation-experimental | 1.4.1 | Apache-2.0 |
| androidx.annotation:annotation-jvm | 1.8.1 | Apache-2.0 |
| androidx.annotation:annotation | 1.8.1 | Apache-2.0 |
| androidx.appcompat:appcompat-resources | 1.7.1 | Apache-2.0 |
| androidx.appcompat:appcompat | 1.7.1 | Apache-2.0 |
| androidx.arch.core:core-common | 2.2.0 | Apache-2.0 |
| androidx.arch.core:core-runtime | 2.2.0 | Apache-2.0 |
| androidx.camera:camera-camera2 | 1.4.2 | Apache-2.0 |
| androidx.camera:camera-core | 1.4.2 | Apache-2.0, BSD-3-Clause, libyuv |
| androidx.camera:camera-lifecycle | 1.4.2 | Apache-2.0 |
| androidx.camera:camera-video | 1.4.2 | Apache-2.0 |
| androidx.camera:camera-view | 1.4.2 | Apache-2.0 |
| androidx.collection:collection-jvm | 1.4.2 | Apache-2.0 |
| androidx.collection:collection | 1.4.2 | Apache-2.0 |
| androidx.concurrent:concurrent-futures-ktx | 1.1.0 | Apache-2.0 |
| androidx.concurrent:concurrent-futures | 1.1.0 | Apache-2.0 |
| androidx.coordinatorlayout:coordinatorlayout | 1.3.0 | Apache-2.0 |
| androidx.core:core-ktx | 1.17.0 | Apache-2.0 |
| androidx.core:core-splashscreen | 1.2.0 | Apache-2.0 |
| androidx.core:core-viewtree | 1.0.0 | Apache-2.0 |
| androidx.core:core | 1.17.0 | Apache-2.0 |
| androidx.cursoradapter:cursoradapter | 1.0.0 | Apache-2.0 |
| androidx.customview:customview | 1.0.0 | Apache-2.0 |
| androidx.drawerlayout:drawerlayout | 1.0.0 | Apache-2.0 |
| androidx.emoji2:emoji2-views-helper | 1.3.0 | Apache-2.0 |
| androidx.emoji2:emoji2 | 1.3.0 | Apache-2.0 |
| androidx.exifinterface:exifinterface | 1.3.2 | Apache-2.0 |
| androidx.fragment:fragment | 1.8.9 | Apache-2.0 |
| androidx.interpolator:interpolator | 1.0.0 | Apache-2.0 |
| androidx.lifecycle:lifecycle-common | 2.6.2 | Apache-2.0 |
| androidx.lifecycle:lifecycle-livedata-core | 2.6.2 | Apache-2.0 |
| androidx.lifecycle:lifecycle-livedata | 2.6.2 | Apache-2.0 |
| androidx.lifecycle:lifecycle-process | 2.6.2 | Apache-2.0 |
| androidx.lifecycle:lifecycle-runtime | 2.6.2 | Apache-2.0 |
| androidx.lifecycle:lifecycle-viewmodel-savedstate | 2.6.2 | Apache-2.0 |
| androidx.lifecycle:lifecycle-viewmodel | 2.6.2 | Apache-2.0 |
| androidx.loader:loader | 1.0.0 | Apache-2.0 |
| androidx.profileinstaller:profileinstaller | 1.4.0 | Apache-2.0 |
| androidx.resourceinspection:resourceinspection-annotation | 1.0.1 | Apache-2.0 |
| androidx.savedstate:savedstate | 1.2.1 | Apache-2.0 |
| androidx.startup:startup-runtime | 1.1.1 | Apache-2.0 |
| androidx.tracing:tracing-ktx | 1.2.0 | Apache-2.0 |
| androidx.tracing:tracing | 1.2.0 | Apache-2.0 |
| androidx.vectordrawable:vectordrawable-animated | 1.1.0 | Apache-2.0 |
| androidx.vectordrawable:vectordrawable | 1.1.0 | Apache-2.0 |
| androidx.versionedparcelable:versionedparcelable | 1.1.1 | Apache-2.0 |
| androidx.viewpager:viewpager | 1.0.0 | Apache-2.0 |
| androidx.webkit:webkit | 1.14.0 | Apache-2.0 |
| com.google.auto.value:auto-value-annotations | 1.6.3 | Apache-2.0 |
| com.google.guava:listenablefuture | 1.0 | Apache-2.0 |
| com.google.zxing:core | 3.5.3 | Apache-2.0 |
| org.apache.cordova:framework | 14.0.1 | Apache-2.0 |
| org.jetbrains.kotlin:kotlin-stdlib | 2.0.21 | Apache-2.0 |
| org.jetbrains.kotlinx:kotlinx-coroutines-android | 1.8.1 | Apache-2.0 |
| org.jetbrains.kotlinx:kotlinx-coroutines-core-jvm | 1.8.1 | Apache-2.0 |
| org.jetbrains.kotlinx:kotlinx-coroutines-core | 1.8.1 | Apache-2.0 |
| org.jetbrains:annotations | 23.0.0 | Apache-2.0 |
| org.jspecify:jspecify | 1.0.0 | Apache-2.0 |

## 项目自有素材

以下 Jstart 品牌与界面素材按项目 Apache-2.0 许可随仓库分发（仓库历史中未记录第三方来源）：

- `webui-frontend/public/For_Login.png`、`webui-frontend/public/favicon.svg`
- `webui-mobile/public/For_Login.png`、`webui-mobile/public/favicon.svg`、`webui-mobile/public/icons.svg`
- Android `res/` 中由 `For_Login.png` 生成的应用图标与启动屏资源

如果后续引入外部图片、图标、字体或商标素材，请在本节登记来源和许可，并随构建产物分发相应声明。

## 构建工具与未打包的依赖

- `webui-mobile/android/gradle/wrapper/gradle-wrapper.jar` 为 Gradle Wrapper，内部包含上游 `META-INF/LICENSE`；`gradlew` 和 `gradlew.bat` 保留原有的版权与 SPDX 许可声明。
- Vite、TypeScript、Sharp/libvips（LGPL）与 Lightning CSS（MPL-2.0）等开发/构建依赖不进入前端运行时 bundle 或 APK。若对外分发 `node_modules` 或整个构建环境，需要另行遵守其许可，包括相应的声明与源码提供义务。

## Python 依赖

Python 依赖不随仓库、前端构建产物或 APK 直接打包；它们由 `pip`/`uv` 按各自许可证安装，`uv.lock` 仅用于锁定版本。

## 重新生成

依赖或 Android 版本变化后执行：

```bash
cd webui-frontend
npm ci
cd ../webui-mobile
npm ci
cd ..
# Android 原生依赖变化时（需要 JDK 21、Android SDK 和 Gradle 缓存）
python scripts/refresh_android_third_party_dependencies.py
python scripts/generate_third_party_notices.py
# 重新生成需要提交的 Web 构建产物
cd webui-frontend
npm run build
cd ../webui-mobile
npm run build
npx cap sync android
```
