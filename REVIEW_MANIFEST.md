# Review Manifest: review-bridge-stage1 v2 (2026-12-10)
## 源码独立链接
- api.py 14911B 315行 https://muse.ai/files/1472459782611676/1141897568446033/ilzeccqbk0yfx1lyquaurrhn/api.py.txt
- coordinator.py 15901B 293行 https://muse.ai/files/1472459782611676/2041730783166193/rlwc91ytxwx2i258ugoxa2r6/coordinator.py.txt
- worker.py 7133B 168行 https://muse.ai/files/1472459782611676/1850985452641905/jyd3gci24ad3a09gsyc0ksq1/worker.py.txt
- queue.py 5586B 138行 https://muse.ai/files/1472459782611676/2166753083932513/0lldwzybvmcc9d1jxrs2xe41/queue.py.txt
- models.py 13127B 196行 https://muse.ai/files/1472459782611676/2237363026873828/o3zxc8fnowzf0fe2kmjojk74/models.py.txt
- artifacts.py 4697B 104行 https://muse.ai/files/1472459782611676/1607758134713192/uz8gpc3k4eihhoj1eaazuw3d/artifacts.py.txt
- storage.py 4869B 113行 https://muse.ai/files/1472459782611676/4479429109053626/auxnyru8rg58sjzbbrfu8l64/storage.py.txt
- registry.py 7109B 152行 https://muse.ai/files/1472459782611676/2277624289451007/jvakbb51jvacicppygatoy5e/registry.py.txt
- 001_initial.py https://muse.ai/files/1472459782611676/1171717905314778/vqm4uyqmfryrd6rclzizd03n/001_initial.py.txt
- 002_tasks.py https://muse.ai/files/1472459782611676/40396679236642782/jh5rumhjtajau5v86prodvrw/002_tasks.py.txt
- 003_turns_dispatches.py https://muse.ai/files/1472459782611676/4663063067308588/a0al5iaqmb3galjrz7hxj5uj/003_turns_dispatches.py.txt
- 004_conversation_locks.py https://muse.ai/files/1472459782611676/2785736968526170/dwgzq0nxo7s113bizff5fvjw/004_conversation_locks.py.txt
- 005_submitted_ms_bigint.py https://muse.ai/files/1472459782611676/1463200272458898/xuihqcxou5z8d0h08idiayk3/005_submitted_ms_bigint.py.txt
## SHA256
a7ade984bdbdda11329768cb4b4b4368cb7c3a9ca3a0d7828a84a3994ac8eecd  001_initial.py
e77c2b35278fdaf0cf8c249210d20e00181eee370ce6ae4ab09f36408d247bb6  002_tasks.py
fa1859c66291553151b186aaab3b1cc7fb6c0112321a4e55e65681c46dad1f3d  003_turns_dispatches.py
1dae64eda4d94a0436343144dbf75b1c4bd316c27d3f5dbe41f9110fc08e85ad  004_conversation_locks.py
d6183c44657c15dea000dc99df3f08aa7e9f7be8efffff44240feb3398f5a39b  005_submitted_ms_bigint.py
3c2e82a256f4764f6fb4f88ce4ee923db809593fb00d9ca4b6d3b038b1fbec1f  api.py
9cf47d8a317a4f2f19f2304765f9ce9dc00f9096975d539105514356aa8ee511  artifacts.py
3c7318b380fc57b922a51392225d190fa83a181f52a29352ebf651d8facf9a01  coordinator.py
df8fcb0bec758572c3aec33fd922a050f1c9c41505cc5fc251c56dd06ddc993a  models.py
ea19edb9abe0b9ed818cfd526d82405c02955e04a28c0bc89045f84630720332  queue.py
8705ebc95c8a8a5a14b2ba1eacbbc05a170c539b40982417b1cbb7c08882c9c2  registry.py
39413abbb76163d06f07a63eb7ccb27dc5293cc93726cbbc8d75cc6f0d6a234c  storage.py
87eded5902b12747619ab722a54d258deaa178b6abd24e96d52434cdf05f32cf  worker.py
校验: 下载后 sha256sum <file> 与上表比对。
历史: stage1 v1 方向通过, v2 补自包含 manifest+源码。
下一步: ChatGPT verdict。
## v3 补齐
ZIP 76002B sha256 aa21258d73b214925f0d8ad734f4f45b58e32e35f8f6c839b652c89490053de9
https://muse.ai/files/1472459782611676/1512569177395186/doj15zimbx0gxyj1jpssno37/review-bridge-stage1.zip
ALL_SOURCE.txt 83801B sha256 4e238d010b8f0c2d17668c751c9d1a9547740de0e35542664db1ae62efc7ba5a
https://muse.ai/files/1472459782611676/1442646218077338/7bs0n2yidrksnw2mn6bgmjjs/ALL_SOURCE.txt
SHA256SUMS https://muse.ai/files/1472459782611676/1849215716375134/p7xr3do984pl9dfl48k1ly8l/SHA256SUMS.txt
DESIGN https://muse.ai/files/1472459782611676/1613306417267426/9i39lmt9oiwkf21hkdfqqqzo/DESIGN.md
INVENTORY https://muse.ai/files/1472459782611676/1907463610611306/vzklxhilpfmpsk4puedx70qj/INVENTORY.md
测试: sha256sum 复算 15/15 一致; ZIP 内文件与独立源码同源复制逐字节一致。
## v4 备用拆分(每份20KB,拼接=ALL_SOURCE.txt 原始哈希不变)
- PART00 https://muse.ai/files/1472459782611676/1879991819666595/6e6ppgfvi9bdxke24uensq9b/SOURCE_PART_00.txt
- PART01 https://muse.ai/files/1472459782611676/1687211059795043/groibix0xocaktq7xguau7qa/SOURCE_PART_01.txt
- PART02 https://muse.ai/files/1472459782611676/1151221894169887/ftxqt0q0ptv0qemh1f38j8qg/SOURCE_PART_02.txt
- PART03 https://muse.ai/files/1472459782611676/1447872250498476/z7gnlah1ns4um639gqg8z364/SOURCE_PART_03.txt
- PART04 https://muse.ai/files/1472459782611676/28915418988136628/kd4t4arfwnyi242h59louxst/SOURCE_PART_04.txt
## SHA256SUMS 全文
a7ade984bdbdda11329768cb4b4b4368cb7c3a9ca3a0d7828a84a3994ac8eecd  001_initial.py
e77c2b35278fdaf0cf8c249210d20e00181eee370ce6ae4ab09f36408d247bb6  002_tasks.py
fa1859c66291553151b186aaab3b1cc7fb6c0112321a4e55e65681c46dad1f3d  003_turns_dispatches.py
1dae64eda4d94a0436343144dbf75b1c4bd316c27d3f5dbe41f9110fc08e85ad  004_conversation_locks.py
d6183c44657c15dea000dc99df3f08aa7e9f7be8efffff44240feb3398f5a39b  005_submitted_ms_bigint.py
3c2e82a256f4764f6fb4f88ce4ee923db809593fb00d9ca4b6d3b038b1fbec1f  api.py
9cf47d8a317a4f2f19f2304765f9ce9dc00f9096975d539105514356aa8ee511  artifacts.py
3c7318b380fc57b922a51392225d190fa83a181f52a29352ebf651d8facf9a01  coordinator.py
df8fcb0bec758572c3aec33fd922a050f1c9c41505cc5fc251c56dd06ddc993a  models.py
ea19edb9abe0b9ed818cfd526d82405c02955e04a28c0bc89045f84630720332  queue.py
8705ebc95c8a8a5a14b2ba1eacbbc05a170c539b40982417b1cbb7c08882c9c2  registry.py
39413abbb76163d06f07a63eb7ccb27dc5293cc93726cbbc8d75cc6f0d6a234c  storage.py
87eded5902b12747619ab722a54d258deaa178b6abd24e96d52434cdf05f32cf  worker.py
34e6100215e8ee323f51e6938972f0a9cd3847179ee0c4b7250675f4c1e2b53f  DESIGN.md
38ecc601d97ce0a4012b5ae15eb4b04a29cba43a6ccd00b8580571e0d9855e62  INVENTORY.md
