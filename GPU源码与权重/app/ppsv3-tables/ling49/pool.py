"""One ORT allocator per worker, never a process-wide patch to ORT classes."""
import threading
import warnings

_lock = threading.Lock()
_registered = False


def register(ort):
    global _registered
    with _lock:
        if not _registered:
            info = ort.OrtMemoryInfo("Cpu", ort.OrtAllocatorType.ORT_ARENA_ALLOCATOR,
                                     0, ort.OrtMemType.DEFAULT)
            cfg = ort.OrtArenaCfg({"max_mem": 0, "arena_extend_strategy": 0})
            ort.create_and_register_allocator(info, cfg)
            _registered = True


class Sessions:
    def __init__(self, ort, shared):
        if shared:
            try:
                register(ort)
            except (RuntimeError, ValueError, AttributeError) as err:
                warnings.warn(f"共享池初始化失败，使用低占用模式：{err}")
                shared = False
        self.shared = shared
        self.ort = ort
        self.SessionOptions = ort.SessionOptions
        self.count = 0

    def InferenceSession(self, path, *, sess_options, providers):
        opt = sess_options
        if self.shared:
            opt.enable_cpu_mem_arena = True
            opt.add_session_config_entry("session.use_env_allocators", "1")
        else:
            opt.enable_cpu_mem_arena = False
            opt.enable_mem_pattern = True
        session = self.ort.InferenceSession(path, sess_options=opt, providers=providers)
        actual = session.get_session_options()
        if session.get_providers() != ["CPUExecutionProvider"] or not actual.enable_mem_reuse:
            raise RuntimeError("Ling49 CPU 推理设置不符")
        if self.shared:
            if not actual.enable_cpu_mem_arena or actual.get_session_config_entry("session.use_env_allocators") != "1":
                raise RuntimeError("共享池配置未生效")
        elif actual.enable_cpu_mem_arena or not actual.enable_mem_pattern:
            raise RuntimeError("低占用模式配置不符")
        self.count += 1
        return session
