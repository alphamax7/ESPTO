
import argparse
import os
import posixpath
import re
import shlex
import shutil
import subprocess
import sys
import tempfile


class ESP32Shell:
    def __init__(self, port="auto", fs_dir="esp32_fs"):
        self.port = port
        self.cwd = "/"
        self.fs_dir = os.path.abspath(fs_dir)
        os.makedirs(self.fs_dir, exist_ok=True)

        self.mpremote = (
            ["mpremote"] if shutil.which("mpremote")
            else [sys.executable, "-m", "mpremote"]
        )

    def to_local_path(self, remote_path):
        rel = remote_path.lstrip("/")
        return os.path.join(self.fs_dir, rel.replace("/", os.sep))

    def to_remote_path(self, local_path):
        rel = os.path.relpath(local_path, self.fs_dir)
        return "/" + rel.replace(os.sep, "/")

    def ensure_remote_dir(self, dir_path):
        ensure_code = f"""
import os
def ensure_dir(d):
    parts = d.strip('/').split('/')
    cur = ''
    for p in parts:
        cur += '/' + p
        try:
            os.mkdir(cur)
        except OSError:
            pass
ensure_dir({dir_path!r})
"""
        return self.remote(ensure_code)

    def sync_push_file(self, local_path, remote_path):
        dir_name = posixpath.dirname(remote_path)
        if dir_name and dir_name != "/":
            self.ensure_remote_dir(dir_name)
        cmd = self.mpremote + ["connect", self.port, "cp", local_path, f":{remote_path}"]
        return subprocess.run(cmd).returncode == 0

    def sync_pull_file(self, remote_path, local_path):
        os.makedirs(os.path.dirname(local_path), exist_ok=True)
        cmd = self.mpremote + ["connect", self.port, "cp", f":{remote_path}", local_path]
        return subprocess.run(cmd).returncode == 0

    def sync_all(self, direction="push"):
        if direction == "pull":
            print(f"[*] Pulling entire filesystem from ESP32 -> '{self.fs_dir}'...")
            list_code = """
import os
def walk(p):
    try:
        for n in os.listdir(p):
            q = p.rstrip('/') + '/' + n
            try:
                s = os.stat(q)
                if s[0] & 0x4000:
                    walk(q)
                else:
                    print('F', q)
            except OSError:
                pass
    except Exception:
        pass
walk('/')
"""
            res = subprocess.run(
                self.mpremote + ["connect", self.port, "exec", list_code],
                capture_output=True, text=True
            )
            count = 0
            for line in res.stdout.splitlines():
                if line.startswith("F "):
                    rpath = line[2:].strip()
                    lpath = self.to_local_path(rpath)
                    print(f"  pulling {rpath} -> {os.path.relpath(lpath, self.fs_dir)}")
                    if self.sync_pull_file(rpath, lpath):
                        count += 1
            print(f"[+] Pull complete: {count} file(s) synchronized to '{os.path.basename(self.fs_dir)}/'.\n")

        elif direction == "push":
            print(f"[*] Pushing local directory '{self.fs_dir}' -> ESP32...")
            count = 0
            for root, dirs, files in os.walk(self.fs_dir):
                for f in files:
                    lpath = os.path.join(root, f)
                    rpath = self.to_remote_path(lpath)
                    print(f"  pushing {os.path.relpath(lpath, self.fs_dir)} -> {rpath}")
                    if self.sync_push_file(lpath, rpath):
                        count += 1
            print(f"[+] Push complete: {count} file(s) synchronized to ESP32.\n")

    def remote(self, code):
        cmd = self.mpremote + [
            "connect", self.port,
            "exec", "exec(" + repr(code) + ")"
        ]
        return subprocess.run(cmd).returncode == 0

    def path(self, value="."):
        if not value.startswith("/"):
            value = posixpath.join(self.cwd, value)
        return posixpath.normpath(value)

    def execute(self, command):
        try:
            args = shlex.split(command)
        except ValueError as e:
            print(e)
            return

        if not args:
            return

        cmd, args = args[0], args[1:]

        if cmd in ("exit", "quit"):
            raise SystemExit

        elif cmd == "help":
            print(f"""
ESP32 Linux-like Shell (Synced with: {os.path.basename(self.fs_dir)}/)
-------------------------------------------------------
py FILE [args]     Run Python script on ESP32 (auto-syncs first)
sync [push|pull]   Sync local '{os.path.basename(self.fs_dir)}/' directory with ESP32
ls [path]          List files
cd [path]          Change directory
pwd                Print working directory
cat FILE           Display file contents
head FILE          First 10 lines
tail FILE          Last 10 lines
mkdir DIR          Create directory
touch FILE         Create empty file (synced)
rm [-r] PATH       Delete file/directory (synced)
cp SOURCE DEST     Copy file
mv SOURCE DEST     Move/rename file
nvim FILE          Edit file in '{os.path.basename(self.fs_dir)}/' & auto-sync to ESP32
echo TEXT          Print text
echo TEXT > FILE   Write to file
echo TEXT >> FILE  Append to file
find [path]        Recursive file listing
df                 Filesystem information
clear              Clear terminal
reboot             Reboot ESP32
help               Show help
exit               Exit shell
""")

        elif cmd == "clear":
            os.system("cls" if os.name == "nt" else "clear")

        elif cmd == "pwd":
            print(self.cwd)

        elif cmd == "cd":
            target = self.path(args[0] if args else "/")
            code = f"""
import os
try:
    if not (os.stat({target!r})[0] & 0x4000):
        raise OSError("Not a directory")
    print("OK")
except Exception as e:
    print("ERROR:", e)
"""
            # Check directory, then update local working directory.
            # The remote filesystem is the source of truth.
            if self.remote(code):
                # A failed check prints ERROR, so verify below instead.
                pass

            # Separate check with explicit status marker.
            result = self.check_directory(target)
            if result:
                self.cwd = target

        elif cmd == "ls":
            target = self.path(args[-1]) if args else self.cwd
            self.remote(f"""
import os
try:
    for name in sorted(os.listdir({target!r})):
        p = {target!r}.rstrip("/") + "/" + name
        try:
            s = os.stat(p)
            kind = "d" if s[0] & 0x4000 else "-"
            print(kind, name, s[6])
        except OSError:
            print("?", name)
except Exception as e:
    print("ls:", e)
""")

        elif cmd == "cat":
            if not args:
                print("Usage: cat FILE")
                return
            target = self.path(args[0])
            self.remote(f"""
try:
    with open({target!r}, "r") as f:
        print(f.read(), end="")
except Exception as e:
    print("cat:", e)
""")

        elif cmd in ("head", "tail"):
            if not args:
                print("Usage:", cmd, "FILE")
                return
            target = self.path(args[0])
            self.remote(f"""
try:
    with open({target!r}) as f:
        lines = f.readlines()
    selected = lines[:10] if {cmd!r} == "head" else lines[-10:]
    for line in selected:
        print(line, end="")
except Exception as e:
    print("{cmd}:", e)
""")

        elif cmd == "mkdir":
            if not args:
                print("Usage: mkdir DIR")
                return
            target = self.path(args[-1])
            recursive = "-p" in args
            self.remote(f"""
import os
try:
    {"os.makedirs(" + repr(target) + ")" if recursive else "os.mkdir(" + repr(target) + ")"}
    print("Created:", {target!r})
except Exception as e:
    print("mkdir:", e)
""")

        elif cmd == "touch":
            if not args:
                print("Usage: touch FILE")
                return
            target = self.path(args[0])
            local_target = self.to_local_path(target)
            os.makedirs(os.path.dirname(local_target), exist_ok=True)
            with open(local_target, "a"):
                pass
            self.sync_push_file(local_target, target)
            print(f"Created: {target} (synced locally and on ESP32)")

        elif cmd == "rm":
            recursive = "-r" in args or "-rf" in args
            targets = [a for a in args if not a.startswith("-")]
            if not targets:
                print("Usage: rm [-r] PATH")
                return
            target = self.path(targets[0])
            if target == "/":
                print("Cannot remove root directory.")
                return
            local_target = self.to_local_path(target)
            if os.path.isfile(local_target):
                try:
                    os.remove(local_target)
                except OSError:
                    pass
            elif os.path.isdir(local_target) and recursive:
                try:
                    shutil.rmtree(local_target)
                except OSError:
                    pass
            self.remote(f"""
import os
def remove(p):
    try:
        mode = os.stat(p)[0]
        if mode & 0x4000:
            if not {recursive!r}:
                raise OSError("Is a directory (use rm -r)")
            for n in os.listdir(p):
                remove(p.rstrip("/") + "/" + n)
            os.rmdir(p)
        else:
            os.remove(p)
    except Exception as e:
        print("rm:", e)
remove({target!r})
""")

        elif cmd in ("cp", "mv"):
            if len(args) != 2:
                print(f"Usage: {cmd} SOURCE DEST")
                return
            src, dst = map(self.path, args)
            operation = (
                f"shutil.copyfile({src!r}, {dst!r})"
                if cmd == "cp" else f"os.rename({src!r}, {dst!r})"
            )
            self.remote(f"""
import os
{"import shutil" if cmd == "cp" else ""}
try:
    {operation}
except Exception as e:
    print("{cmd}:", e)
""")

        elif cmd == "echo":
            text = command[4:].strip()
            match = re.match(r'^(.*?)\s*(>>|>)\s*(.+)$', text)
            if match:
                content, operator, filename = match.groups()
                try:
                    value = shlex.split(content)
                    value = " ".join(value)
                except ValueError:
                    value = content

                target = self.path(shlex.split(filename)[0])
                mode = "a" if operator == ">>" else "w"
                self.remote(f"""
try:
    with open({target!r}, {mode!r}) as f:
        f.write({value + chr(10)!r})
except Exception as e:
    print("echo:", e)
""")
            else:
                print(text.strip('"').strip("'"))

        elif cmd == "find":
            target = self.path(args[0]) if args else self.cwd
            self.remote(f"""
import os
def walk(p):
    try:
        for n in os.listdir(p):
            q = p.rstrip("/") + "/" + n
            print(q)
            try:
                if os.stat(q)[0] & 0x4000:
                    walk(q)
            except OSError:
                pass
    except Exception as e:
        print("find:", e)
walk({target!r})
""")

        elif cmd == "df":
            self.remote("""
import os
try:
    s = os.statvfs("/")
    total = s[0] * s[2]
    free = s[0] * s[3]
    print("Filesystem: /")
    print("Total:", total, "bytes")
    print("Used:", total-free, "bytes")
    print("Free:", free, "bytes")
except Exception as e:
    print("df:", e)
""")

        elif cmd == "reboot":
            self.remote("""
import machine
machine.reset()
""")

        elif cmd in ("py", "python"):
            if not args:
                print(f"Usage: {cmd} FILE [args...]")
                return
            target = self.path(args[0])
            local_target = self.to_local_path(target)

            # If local file exists, auto-sync it before running
            if os.path.exists(local_target):
                print(f"[*] Syncing '{os.path.relpath(local_target, self.fs_dir)}' -> ESP32 '{target}'...")
                self.sync_push_file(local_target, target)
                print(f"[*] Running '{target}' on ESP32:\n" + "-" * 40)
                cmd_run = self.mpremote + ["connect", self.port, "run", local_target] + args[1:]
                subprocess.run(cmd_run)
                print("-" * 40)
            else:
                # If only on ESP32 remote
                print(f"[*] Running remote '{target}' on ESP32:\n" + "-" * 40)
                cmd_run = self.mpremote + ["connect", self.port, "exec", f"exec(open({target!r}).read())"]
                subprocess.run(cmd_run)
                print("-" * 40)

        elif cmd == "sync":
            direction = args[0].lower() if args else "push"
            if direction not in ("push", "pull"):
                print("Usage: sync [push|pull]")
                return
            self.sync_all(direction)

        elif cmd in ("nvim", "vim", "vi", "nano", "edit"):
            if not args:
                print(f"Usage: {cmd} FILE")
                return
            self.edit_file(args[0], editor=cmd if cmd in ("nvim", "vim", "nano") else "nvim")

        else:
            print(f"{cmd}: command not found. Type 'help'.")

    def edit_file(self, filename, editor="nvim"):
        editor_path = shutil.which(editor)
        if not editor_path:
            for candidate in ("nvim", "vim", "nano", os.environ.get("EDITOR", "")):
                if candidate and shutil.which(candidate):
                    editor_path = shutil.which(candidate)
                    print(f"Editor '{editor}' not found in PATH, using '{candidate}'.")
                    break

        if not editor_path:
            print(f"Error: Editor '{editor}' not found in PATH.")
            print("Please ensure Neovim is installed and available in your environment.")
            return

        target = self.path(filename)
        local_file = self.to_local_path(target)
        os.makedirs(os.path.dirname(local_file), exist_ok=True)

        # If not present locally, check if it exists on ESP32 and pull it
        if not os.path.exists(local_file):
            check_code = f"""
import os
try:
    s = os.stat({target!r})
    print("EXISTS")
except Exception:
    print("NEW")
"""
            res = subprocess.run(
                self.mpremote + ["connect", self.port, "exec", check_code],
                capture_output=True, text=True
            )
            if "EXISTS" in res.stdout:
                print(f"[*] Pulling '{target}' from ESP32 to '{os.path.relpath(local_file, self.fs_dir)}'...")
                self.sync_pull_file(target, local_file)
            else:
                print(f"[*] New file in '{os.path.relpath(local_file, self.fs_dir)}'")
                with open(local_file, "w", encoding="utf-8") as f:
                    pass

        initial_content = None
        if os.path.exists(local_file):
            with open(local_file, "rb") as f:
                initial_content = f.read()

        # Launch Neovim / editor locally on the synced file
        try:
            subprocess.run([editor_path, local_file])
        except Exception as e:
            print(f"Error launching '{editor_path}': {e}")
            return

        if not os.path.exists(local_file):
            print("File was removed during editing. No changes uploaded.")
        else:
            with open(local_file, "rb") as f:
                new_content = f.read()

            if new_content == initial_content:
                print("No changes saved.")
            else:
                print(f"[*] Auto-syncing '{os.path.relpath(local_file, self.fs_dir)}' -> ESP32 '{target}'...")
                if self.sync_push_file(local_file, target):
                    print(f"[+] Successfully saved and uploaded '{target}' ({len(new_content)} bytes).")
                else:
                    print(f"[-] Failed to upload '{target}' to ESP32.")

    def check_directory(self, target):
        marker = "DIR_OK_ESP32"
        code = f"""
import os
try:
    if os.stat({target!r})[0] & 0x4000:
        print({marker!r})
except Exception:
    pass
"""
        result = subprocess.run(
            self.mpremote + [
                "connect", self.port, "exec", code
            ],
            capture_output=True, text=True
        )
        return marker in result.stdout

    def run(self):
        print("ESP32 MicroPython Shell")
        print(f"Local Synced Directory : {self.fs_dir}")
        print("Type 'help' for commands, 'py <file>' to run code.\n")

        try:
            while True:
                try:
                    command = input(f"esp32:{self.cwd}$ ")
                    self.execute(command)
                except KeyboardInterrupt:
                    print("^C")
                except EOFError:
                    break
        except SystemExit:
            pass

        print("\nDisconnected.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("-p", "--port", default="auto", help="Serial port or network address")
    parser.add_argument("-d", "--dir", default="esp32_fs", help="Local directory synced with ESP32")
    args = parser.parse_args()

    ESP32Shell(port=args.port, fs_dir=args.dir).run()

