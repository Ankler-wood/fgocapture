# Windows 构建与验证

以 GitHub 的源码标签为起点，在独立空目录中构建。不要在装有个人配置、证书或抓包数据的目录内构建。发行包在 Windows x64 上使用 Python 3.15.2、mitmproxy 12.3.1、PyInstaller 6.22.3 以及系统 .NET Framework 4.x C# 编译器。需要含 Tk 的 Python。

## 运行离线测试

先在项目根目录运行 setup_env.bat 创建虚拟环境。下面的检查不连接真实设备。

~~~powershell
.venv\Scripts\python.exe -B tests\selftest_adb.py
.venv\Scripts\python.exe -B tests\offline.py
.venv\Scripts\python.exe -B tests\selftest_android.py
.venv\Scripts\python.exe -B tests\selftest_instances.py
.venv\Scripts\python.exe -B tests\selftest_guidance.py
.venv\Scripts\python.exe -B tests\selftest_reports.py
.venv\Scripts\python.exe -B tests\selftest_names.py
.venv\Scripts\python.exe -B tests\selftest_body_names.py
.venv\Scripts\python.exe -B tests\selftest_import_guard.py
~~~

## 构建

- 发布前核对实际依赖与 tools/notices 下的两个离线附录。升级组件时同步更新对应版本的版权、许可、通知及适用的源码提供方式。runtime.txt 汇集构建环境中的 Python、Python 包、载荷自带许可及上游 Tcl/Tk 和 mitmproxy_rs 许可，重复文本合并署名。platform-tools-36.0.0.txt 保留 Google 发行通知，统一换行、两处混合缩进和行尾空白。仅将这两份通知追加至发行包 readme.txt。

运行 build_exe.bat 可生成本地未签名版本。同名发行包或 EXE 存在时停止，不覆盖。只需验证内嵌载荷时可运行 build_exe.bat --payload-only。工具会重新生成 build、dist 和 tools/app.zip，请在独立工作目录内执行。

- tools/build.py 负责整合版本、载荷哈希、内嵌教程、启动器与 ZIP。版本来自 diagnostics.py，capture.py 会检查版本一致性。
- FGOCapture.spec 使用 tools/release_filter.py 在构建副本中排除引擎自带的示例密钥和关联功能，同时检查源码和冻结模块。依赖版本或结构变化时需要重新审查，检查不通过请停止分发。
- 仅发行维护者可在具备对应代码签名证书和正常脚本执行权限的环境使用 build_exe.bat --sign。脚本只选择指定指纹的现有签名身份，不新建或导出证书。签名工具无法运行时请先停止发行，勿更改系统安全策略。
- 本地重建受编译器、依赖版本、构建时间和签名影响。比较相同工具链下的载荷摘要与功能，独立构建的外层文件哈希通常不同。

## 发布前核对

1. 只暂存经审查的源码、测试、构建脚本和公共文档，检查差异、提交身份和远端历史。不要提交环境文件、缓存、个人路径、密钥、日志、抓包数据或可执行发行物。
2. 在独立目录验证签名、版本、内置 ADB、无设备界面及脱敏示例。检查压缩包内仅有 FGOCapture.exe 与 readme.txt，且说明中的文件哈希与 EXE 一致。
3. 在发行页与 README 同步公布 ZIP、EXE 的 SHA-256 及签名指纹。每个版本使用独立标签和文件名，保留历史版本。不要覆盖已发布标签。回退时等待任务收尾，退出后改用原独立目录的上个版本。
