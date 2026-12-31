ESP32 SH1106 Wi-Fi Image Streamer

Files:
  main.py          ESP32 MicroPython TCP receiver
  wifi_config.py   Wi-Fi credentials (edit before upload)
  pc_sender_wifi.py Windows Python sender

ESP32 setup:
  1. Put sh1106.py, main.py and wifi_config.py in one PC folder.
  2. Edit wifi_config.py with your Wi-Fi SSID and password.
  3. Upload:
       mpremote connect COM6 fs cp sh1106.py :sh1106.py
       mpremote connect COM6 fs cp wifi_config.py :wifi_config.py
       mpremote connect COM6 fs cp main.py :main.py
       mpremote connect COM6 reset
  4. Read the ESP32 IP address printed in mpremote REPL or shown on OLED.

PC setup (Windows):
  py -m pip install pillow
  py pc_sender_wifi.py --ip ESP32_IP --image .\photo.jpg

Example:
  py pc_sender_wifi.py --ip 192.168.1.123 --image .\pic_to_yellow.png --repeat --fps 5

Notes:
  - PC and ESP32 must be on the same Wi-Fi/LAN.
  - Use the IP displayed on the OLED; do not assume the example IP.
  - Keep USB connected for power and mpremote. Image data travels over Wi-Fi.
  - TCP port 5000 must be allowed by Windows/network firewall if applicable.
  - Images are resized/cropped to 128x64 and converted to monochrome.
  - Ctrl+C stops the PC sender. Reset ESP32 to restart its receiver.
