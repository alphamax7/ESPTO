"""
ESP32 MicroPython File Manager
Run directly from your PC via:
    mpremote run file_manager.py
    (or: mpremote connect <IP> run file_manager.py)

Provides an interactive shell to explore, view, create, copy, delete,
and execute files directly on the ESP32 filesystem.
"""

import gc
import os
import sys

VERSION = "1.0.0"


def format_size(bytes_val):
    if bytes_val < 1024:
        return f"{bytes_val} B"
    elif bytes_val < 1024 * 1024:
        return f"{bytes_val / 1024:.1f} KB"
    else:
        return f"{bytes_val / (1024 * 1024):.2f} MB"


def get_disk_info(path="/"):
    try:
        s = os.statvfs(path)
        block_size = s[0]
        total_blocks = s[2]
        free_blocks = s[3]
        total_size = block_size * total_blocks
        free_size = block_size * free_blocks
        used_size = total_size - free_size
        return total_size, used_size, free_size
    except Exception as e:
        return 0, 0, 0


def cmd_df(args):
    total, used, free = get_disk_info()
    gc.collect()
    free_ram = gc.mem_free()
    alloc_ram = gc.mem_alloc()

    print("\n--- System & Flash Storage ---")
    print(f" Flash Total : {format_size(total)}")
    print(f" Flash Used  : {format_size(used)} ({(used/total*100) if total else 0:.1f}%)")
    print(f" Flash Free  : {format_size(free)} ({(free/total*100) if total else 0:.1f}%)")
    print(f" RAM Free    : {format_size(free_ram)}")
    print(f" RAM Alloc   : {format_size(alloc_ram)}")
    print("------------------------------\n")


def cmd_ls(args):
    path = args[0] if args else "."
    try:
        entries = os.ilistdir(path)
    except Exception as e:
        print(f"Error reading '{path}': {e}")
        return

    print(f"\nDirectory listing of '{os.getcwd() if path == '.' else path}':")
    print(f"{'TYPE':<6} {'SIZE':<10} {'NAME'}")
    print("-" * 35)

    items = list(entries)
    # Sort directories first, then alphabetically
    items.sort(key=lambda x: (0 if x[1] == 0x4000 else 1, x[0].lower()))

    total_files = 0
    total_bytes = 0

    for item in items:
        name = item[0]
        type_flag = item[1]
        size = item[3] if len(item) > 3 else 0

        if type_flag == 0x4000:  # Directory
            print(f"<DIR>  {'':<10} {name}/")
        else:  # File
            print(f"FILE   {format_size(size):<10} {name}")
            total_files += 1
            total_bytes += size

    print("-" * 35)
    print(f"{total_files} file(s), total {format_size(total_bytes)}\n")


def cmd_cat(args):
    if not args:
        print("Usage: cat <filename>")
        return
    filename = args[0]
    try:
        with open(filename, "r") as f:
            print(f"\n--- [ {filename} ] ---")
            line_no = 1
            for line in f:
                print(f"{line_no:4d} | {line}", end="" if line.endswith("\n") else "\n")
                line_no += 1
            print(f"--- [ EOF ({line_no - 1} lines) ] ---\n")
    except Exception as e:
        print(f"Error reading file '{filename}': {e}")


def cmd_write(args):
    if not args:
        print("Usage: write <filename>")
        return
    filename = args[0]
    print(f"\nEnter text for '{filename}'.")
    print("Type ':w' on a new line to save and exit, or ':q' to cancel.\n")

    lines = []
    line_no = 1
    while True:
        try:
            line = input(f"{line_no:3d} > ")
            if line.strip() == ":w":
                try:
                    with open(filename, "w") as f:
                        for l in lines:
                            f.write(l + "\n")
                    print(f"Saved {len(lines)} line(s) to '{filename}'.\n")
                except Exception as e:
                    print(f"Error saving: {e}")
                break
            elif line.strip() == ":q":
                print("Cancelled. Nothing saved.\n")
                break
            lines.append(line)
            line_no += 1
        except KeyboardInterrupt:
            print("\nAborted.")
            break


def cmd_append(args):
    if not args:
        print("Usage: append <filename>")
        return
    filename = args[0]
    print(f"\nAppending to '{filename}'. Type ':w' to save or ':q' to cancel.\n")
    lines = []
    while True:
        try:
            line = input(" > ")
            if line.strip() == ":w":
                try:
                    with open(filename, "a") as f:
                        for l in lines:
                            f.write(l + "\n")
                    print(f"Appended {len(lines)} line(s) to '{filename}'.\n")
                except Exception as e:
                    print(f"Error: {e}")
                break
            elif line.strip() == ":q":
                print("Cancelled.\n")
                break
            lines.append(line)
        except KeyboardInterrupt:
            print("\nAborted.")
            break


def cmd_cd(args):
    path = args[0] if args else "/"
    try:
        os.chdir(path)
    except Exception as e:
        print(f"cd error: {e}")


def cmd_pwd(args):
    print(os.getcwd())


def cmd_mkdir(args):
    if not args:
        print("Usage: mkdir <dirname>")
        return
    try:
        os.mkdir(args[0])
        print(f"Created directory '{args[0]}'")
    except Exception as e:
        print(f"mkdir error: {e}")


def cmd_rm(args):
    if not args:
        print("Usage: rm <filename>")
        return
    target = args[0]
    try:
        os.remove(target)
        print(f"Removed '{target}'")
    except Exception as e:
        # Check if it was a directory
        try:
            os.rmdir(target)
            print(f"Removed directory '{target}'")
        except Exception as e2:
            print(f"rm error: {e}")


def cmd_cp(args):
    if len(args) < 2:
        print("Usage: cp <source> <destination>")
        return
    src, dst = args[0], args[1]
    try:
        with open(src, "rb") as fsrc:
            with open(dst, "wb") as fdst:
                buf = bytearray(512)
                total = 0
                while True:
                    n = fsrc.readinto(buf)
                    if not n:
                        break
                    fdst.write(buf[:n])
                    total += n
        print(f"Copied '{src}' -> '{dst}' ({format_size(total)})")
    except Exception as e:
        print(f"cp error: {e}")


def cmd_mv(args):
    if len(args) < 2:
        print("Usage: mv <source> <destination>")
        return
    try:
        os.rename(args[0], args[1])
        print(f"Renamed '{args[0]}' -> '{args[1]}'")
    except Exception as e:
        print(f"mv error: {e}")


def cmd_tree(args):
    start_path = args[0] if args else "."

    def walk(path, prefix=""):
        try:
            entries = sorted(os.ilistdir(path), key=lambda x: (0 if x[1] == 0x4000 else 1, x[0]))
        except Exception:
            return
        count = len(entries)
        for i, entry in enumerate(entries):
            name = entry[0]
            is_dir = entry[1] == 0x4000
            is_last = i == count - 1
            connector = "\\-- " if is_last else "|-- "
            sub_prefix = "    " if is_last else "|   "
            if is_dir:
                print(f"{prefix}{connector}{name}/")
                walk(f"{path}/{name}".replace("//", "/"), prefix + sub_prefix)
            else:
                size = entry[3] if len(entry) > 3 else 0
                print(f"{prefix}{connector}{name} ({format_size(size)})")

    print(f"\n{start_path}/")
    walk(start_path)
    print()


def cmd_run(args):
    if not args:
        print("Usage: run <script.py>")
        return
    filename = args[0]
    try:
        print(f"--- Running '{filename}' ---")
        with open(filename, "r") as f:
            code = f.read()
        global_scope = {"__name__": "__main__"}
        exec(code, global_scope)
        print(f"--- Finished '{filename}' ---\n")
    except Exception as e:
        print(f"Execution error in '{filename}': {e}\n")


def cmd_help(args):
    print(f"""
ESP32 File Manager v{VERSION} Commands:
  ls [path]             List files and directories
  tree [path]           View directory tree hierarchy
  cat <file>            Print file contents with line numbers
  write <file>          Create a new file (:w to save, :q to quit)
  append <file>         Append text to an existing file
  cd <dir>              Change working directory
  pwd                   Print current working directory
  mkdir <dir>           Create a new directory
  rm <file|dir>         Delete a file or empty directory
  cp <src> <dst>        Copy file
  mv <src> <dst>        Rename or move file
  run <file.py>         Execute a Python script on the ESP32
  df                    Show flash memory and RAM usage
  clear                 Clear terminal screen
  help                  Show this help menu
  exit / quit           Exit file manager
""")


COMMANDS = {
    "ls": cmd_ls,
    "dir": cmd_ls,
    "cat": cmd_cat,
    "type": cmd_cat,
    "view": cmd_cat,
    "write": cmd_write,
    "edit": cmd_write,
    "append": cmd_append,
    "cd": cmd_cd,
    "pwd": cmd_pwd,
    "mkdir": cmd_mkdir,
    "rm": cmd_rm,
    "del": cmd_rm,
    "cp": cmd_cp,
    "copy": cmd_cp,
    "mv": cmd_mv,
    "rename": cmd_mv,
    "tree": cmd_tree,
    "run": cmd_run,
    "exec": cmd_run,
    "df": cmd_df,
    "info": cmd_df,
    "help": cmd_help,
    "?": cmd_help,
    "clear": lambda args: print("\033[2J\033[H", end=""),
}


def main():
    print(f"\n=======================================================")
    print(f"   ESP32 MicroPython File Manager v{VERSION}")
    print(f"=======================================================")
    print("Type 'help' for available commands or 'exit' to quit.\n")
    cmd_df([])

    while True:
        try:
            cwd = os.getcwd()
            prompt = f"esp32:{cwd}> "
            line = input(prompt).strip()
            if not line:
                continue

            parts = line.split()
            cmd = parts[0].lower()
            args = parts[1:]

            if cmd in ("exit", "quit", "q"):
                print("Exiting file manager. Returning to host.\n")
                break

            if cmd in COMMANDS:
                COMMANDS[cmd](args)
            else:
                print(f"Unknown command: '{cmd}'. Type 'help' for command list.")

        except KeyboardInterrupt:
            print("\n(Use 'exit' to quit)")
        except EOFError:
            break
        except Exception as e:
            print(f"Unexpected error: {e}")


if __name__ == "__main__":
    main()
