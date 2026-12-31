"""Linux-only, single-threaded selector child. Load modules before calling."""
import ctypes as ct
import errno
import os
import sys

# libseccomp: SCMP_ACT_ERRNO(EACCES) by default; no path open or network.
_DENY = 0x00050000 | errno.EACCES
_ALLOW = 0x7FFF0000
_CALLS = (
    "read write close fstat lseek brk mmap munmap mremap madvise mprotect "
    "rt_sigaction rt_sigprocmask rt_sigreturn exit exit_group futex "
    "clock_gettime getpid gettid"
).split()


def version():
    """Record the native dependency separately from the locked Python packages."""
    class Version(ct.Structure):
        _fields_ = [(k, ct.c_uint) for k in ("major", "minor", "micro")]

    lib = ct.CDLL("libseccomp.so.2")
    lib.seccomp_version.restype = ct.POINTER(Version)
    v = lib.seccomp_version().contents
    return f"{v.major}.{v.minor}.{v.micro}"


def restrict_files():
    """Irreversibly restrict this fresh child. Any exception must stop the job.

    Launch with close_fds=True, three pipes, a clean environment and no threads.
    Files already open are NOT revoked. This is a boundary against leaked input,
    not a mechanism for executing untrusted programs.
    """
    if sys.platform != "linux":
        raise RuntimeError("the selector requires Linux with libseccomp.so.2")
    lib = ct.CDLL("libseccomp.so.2")
    lib.seccomp_init.restype = ct.c_void_p
    ctx = ct.c_void_p(lib.seccomp_init(_DENY))
    if not ctx.value:
        raise RuntimeError("seccomp_init failed")
    try:
        for name in _CALLS:
            nr = lib.seccomp_syscall_resolve_name(name.encode("ascii"))
            if nr < 0 or lib.seccomp_rule_add(ctx, _ALLOW, nr, 0) != 0:
                raise RuntimeError(f"seccomp rule unavailable: {name}")
        if lib.seccomp_load(ctx) != 0:
            raise RuntimeError("cannot apply selector seccomp policy")
    finally:
        lib.seccomp_release(ctx)

    # Verify enforcement. Any unexpected result aborts before reading input.
    try:
        fd = os.open(os.devnull, os.O_RDONLY)
    except PermissionError as exc:
        if exc.errno != errno.EACCES:
            raise
    else:
        os.close(fd)
        raise RuntimeError("selector filesystem isolation failed")
