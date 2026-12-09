"""The children's seccomp filter, evaluated instruction by instruction as the kernel would."""

import errno

import pytest

import seccomp

ARCHES = sorted(seccomp.SYSCALLS)
EPERM = seccomp.RET_ERRNO | errno.EPERM


@pytest.fixture(params=ARCHES)
def arch(request):
    return request.param


def verdict(arch, name, arg0=0):
    return seccomp.run(seccomp.program(arch), seccomp.SYSCALLS[arch][name], seccomp.AUDIT_ARCH[arch], arg0)


def test_every_denied_call_is_refused(arch):
    for name in seccomp.DENIED:
        assert verdict(arch, name) == EPERM, name


@pytest.mark.parametrize("nr", [0, 1, 2, 3, 59, 63, 93, 221, 222, 260, 261])
def test_ordinary_calls_pass(arch, nr):
    # read, write, openat-era calls and execve on either table; none is on the list.
    if nr in seccomp.SYSCALLS[arch].values():
        pytest.skip("on the list for this arch")
    assert seccomp.run(seccomp.program(arch), nr, seccomp.AUDIT_ARCH[arch]) == seccomp.RET_ALLOW


def test_threads_and_fork_pass_but_namespaces_do_not(arch):
    thread = 0x003D0F00  # CLONE_VM|FS|FILES|SIGHAND|THREAD|SYSVSEM|SETTLS|PARENT_SETTID|CHILD_CLEARTID
    vfork = 0x00004000 | 0x00000100 | 17  # CLONE_VFORK|CLONE_VM|SIGCHLD
    assert verdict(arch, "clone", thread) == seccomp.RET_ALLOW
    assert verdict(arch, "clone", vfork) == seccomp.RET_ALLOW
    for flag in (0x00020000, 0x02000000, 0x04000000, 0x08000000, 0x10000000, 0x20000000, 0x40000000, 0x80):
        assert verdict(arch, "clone", vfork | flag) == EPERM, hex(flag)


def test_clone3_falls_back(arch):
    assert verdict(arch, "clone3") == seccomp.RET_ERRNO | errno.ENOSYS


def test_another_abi_is_killed(arch):
    other = {"x86_64": 0x40000003, "aarch64": 0x40000028}[arch]  # i386, arm
    assert seccomp.run(seccomp.program(arch), 0, other) == seccomp.RET_KILL_PROCESS


def test_x32_calls_are_killed():
    prog = seccomp.program("x86_64")
    unshare_x32 = seccomp.X32_SYSCALL_BIT | seccomp.SYSCALLS["x86_64"]["unshare"]
    assert seccomp.run(prog, unshare_x32, seccomp.AUDIT_ARCH["x86_64"]) == seccomp.RET_KILL_PROCESS


def test_both_tables_name_the_same_calls():
    assert set(seccomp.SYSCALLS["x86_64"]) == set(seccomp.SYSCALLS["aarch64"])


def test_jumps_stay_inside_the_program(arch):
    prog = seccomp.program(arch)
    assert len(prog) < 4096
    for pc, (code, jt, jf, _k) in enumerate(prog):
        if code in (seccomp.BPF_JEQ_K, seccomp.BPF_JGE_K, seccomp.BPF_JSET_K):
            assert pc + 1 + max(jt, jf) < len(prog)
    assert prog[-1] == (seccomp.BPF_RET_K, 0, 0, seccomp.RET_ALLOW)


def test_an_unknown_machine_is_refused():
    with pytest.raises(RuntimeError):
        seccomp.program("riscv64")
