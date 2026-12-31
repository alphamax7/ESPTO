
import argparse
import shutil
import subprocess
import sys
from pathlib import Path


class MPRemoteManager:
    def __init__(self, port="auto"):
        self.port = port

        if shutil.which("mpremote"):
            self.base_cmd = ["mpremote"]
        else:
            self.base_cmd = [sys.executable, "-m", "mpremote"]

    def run(self, *args):
        cmd = self.base_cmd + ["connect", self.port] + list(args)

        print("\n$", " ".join(cmd))
        result = subprocess.run(cmd)
        if result.returncode != 0:
            print(f"\n[ERROR] Command failed: {result.returncode}")
        return result.returncode == 0

    def list_files(self, path=":"):
        return self.run("fs", "tree", path)

    def upload(self, local, remote):
        if not Path(local).exists():
            print("[ERROR] Local file does not exist.")
            return

        return self.run(
            "fs", "cp", "-r", str(local), ":" + remote.lstrip(":")
        )

    def download(self, remote, local):
        return self.run(
            "fs", "cp", "-r",
            ":" + remote.lstrip(":"),
            str(local)
        )

    def delete(self, remote):
        path = ":" + remote.lstrip(":")
        confirm = input(f"Delete remote {remote}? (y/N): ")

        if confirm.lower() == "y":
            return self.run("fs", "rm", "-r", path)

    def mkdir(self, remote):
        return self.run("fs", "mkdir", remote.lstrip(":"))

    def cat(self, remote):
        return self.run("fs", "cat", remote.lstrip(":"))

    def space(self):
        return self.run("df")

    def devices(self):
        cmd = self.base_cmd + ["connect", "list"]
        subprocess.run(cmd)

    def menu(self):
        while True:
            print("""
====================================
       MPREMOTE FILE MANAGER
====================================
1. List remote files (tree)
2. Upload file/folder
3. Download file/folder
4. Delete remote file/folder
5. Create remote directory
6. View remote file
7. Filesystem storage information
8. List connected devices
0. Exit
====================================
""")

            choice = input("Select: ").strip()

            if choice == "1":
                path = input("Remote path [default :]: ").strip() or ":"
                self.list_files(path)

            elif choice == "2":
                local = input("Local file/folder: ").strip().strip('"')
                remote = input("Remote destination: ").strip()
                self.upload(local, remote)

            elif choice == "3":
                remote = input("Remote file/folder: ").strip()
                local = input("Local destination: ").strip().strip('"')
                self.download(remote, local)

            elif choice == "4":
                remote = input("Remote path: ").strip()
                self.delete(remote)

            elif choice == "5":
                remote = input("Remote directory: ").strip()
                self.mkdir(remote)

            elif choice == "6":
                remote = input("Remote file: ").strip()
                self.cat(remote)

            elif choice == "7":
                self.space()

            elif choice == "8":
                self.devices()

            elif choice == "0":
                print("Exiting...")
                break

            else:
                print("Invalid selection.")


def main():
    parser = argparse.ArgumentParser(
        description="MicroPython device filesystem manager"
    )
    parser.add_argument(
        "-p", "--port",
        default="auto",
        help="Serial port, e.g. COM3 or /dev/ttyUSB0"
    )

    args = parser.parse_args()

    manager = MPRemoteManager(args.port)
    manager.menu()


if __name__ == "__main__":
    main()

