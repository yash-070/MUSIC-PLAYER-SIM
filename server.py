import socket
import ssl
import threading
import subprocess
import os
import time

HOST = "0.0.0.0"
PORT = 5000
CHUNK = 4096

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SONG_FOLDER = os.path.join(BASE_DIR, "songs")
CERT_FILE = os.path.join(BASE_DIR, "server_cert.pem")
KEY_FILE = os.path.join(BASE_DIR, "server_key.pem")

FFMPEG_PATH = r"C:\ffmpeg-8.0.1-essentials_build\bin\ffmpeg.exe"

SAMPLE_RATE = 44100
CHANNELS = 2
BYTES_PER_SAMPLE = 2
BYTES_PER_SECOND = SAMPLE_RATE * CHANNELS * BYTES_PER_SAMPLE


def client_listener(conn, addr, client_state):
    """Background thread that listens for commands. Timeout removed to support pausing."""
    buffer = ""
    while client_state['connected']:
        try:
            data = conn.recv(1024).decode()
            if not data:
                break
            
            buffer += data
            while '\n' in buffer:
                line, buffer = buffer.split('\n', 1)
                line = line.strip()
                
                if line.startswith("QOS:"):
                    metric = line.split(":")[1]
                    print(f"[{addr}] QoS Report: {metric}")
                    if metric == "BUFFER_STARVING": client_state['burst_mode'] = True
                    elif metric == "BUFFER_HEALTHY": client_state['burst_mode'] = False
                
                elif line.startswith("CMD:CHOICE:"):
                    client_state['current_choice'] = int(line.split(":")[2])
                    print(f"[{addr}] Client selected song ID: {client_state['current_choice']}")
                
                elif line == "CMD:NEXT":
                    print(f"[{addr}] Received NEXT command. Halting current stream.")
                    client_state['stop_current'] = True

        except (ConnectionResetError, BrokenPipeError):
            break
        except Exception as e:
            print(f"[{addr}] Listener error: {e}")
            break
            
    client_state['connected'] = False


def handle_client(conn, addr):
    print(f"\n[+] New Client connected: {addr}")
    
    client_state = {
        'connected': True, 
        'burst_mode': True,
        'current_choice': None,
        'stop_current': False
    }

    threading.Thread(target=client_listener, args=(conn, addr, client_state), daemon=True).start()

    try:
        songs = sorted(os.listdir(SONG_FOLDER))
        
        while client_state['connected']:
            print(f"[{addr}] Sending menu...")
            song_list = "---MENU_START---\n"
            for i, song in enumerate(songs, start=1):
                song_list += f"{i}. {song}\n"
            song_list += "---MENU_END---\n"
            conn.sendall(song_list.encode())

            client_state['current_choice'] = None
            client_state['stop_current'] = False
            
            while client_state['current_choice'] is None and client_state['connected']:
                time.sleep(0.1)
                
            if not client_state['connected']:
                break

            choice = client_state['current_choice'] - 1
            if choice < 0 or choice >= len(songs):
                print(f"[{addr}] Invalid selection.")
                continue

            song = songs[choice]
            path = os.path.join(SONG_FOLDER, song)
            print(f"[{addr}] Starting ffmpeg for: {song}")

            process = subprocess.Popen(
                [
                    FFMPEG_PATH, "-i", path, "-f", "s16le", "-acodec", "pcm_s16le",
                    "-ac", str(CHANNELS), "-ar", str(SAMPLE_RATE), "-"
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL
            )

            header = f"{SAMPLE_RATE},{CHANNELS},{BYTES_PER_SAMPLE}\n"
            conn.sendall(header.encode())

            start_time = time.time()
            bytes_sent = 0

            while client_state['connected'] and not client_state['stop_current']:
                data = process.stdout.read(CHUNK)
                
                if not data:
                    print(f"[{addr}] Song finished naturally.")
                    break 

                conn.sendall(data)
                bytes_sent += len(data)

                if not client_state['burst_mode']:
                    expected_time = bytes_sent / BYTES_PER_SECOND
                    actual_time = time.time() - start_time
                    sleep_time = expected_time - actual_time
                    if sleep_time > 0:
                        time.sleep(sleep_time)

            print(f"[{addr}] Cleaning up ffmpeg process...")
            process.terminate()
            process.wait()
            
            time.sleep(0.2) 
            if client_state['connected']:
                conn.sendall(b"---EOF_SONG---")
                print(f"[{addr}] Sent EOF marker to client.")

    except Exception as e:
        print(f"[{addr}] Disconnected unexpectedly: {e}")
    finally:
        client_state['connected'] = False
        conn.close()
        print(f"[-] Client connection closed: {addr}")


def start_server():
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(CERT_FILE, KEY_FILE)

    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind((HOST, PORT))
    server.listen(5)

    secure_server = context.wrap_socket(server, server_side=True)
    print("Continuous Streaming server running on port", PORT)

    try:
        while True:
            conn, addr = secure_server.accept()
            threading.Thread(target=handle_client, args=(conn, addr), daemon=True).start()
    except KeyboardInterrupt:
        print("\nShutting down server safely.")
    finally:
        secure_server.close()

if __name__ == "__main__":
    start_server()