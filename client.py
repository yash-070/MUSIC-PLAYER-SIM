import socket
import ssl
import pyaudio
import threading
import queue
import time

HOST = "192.168.29.55"
PORT = 5000
CHUNK = 4096

MAX_BUFFER_SIZE = 400  
LOW_WATERMARK = 30     
HIGH_WATERMARK = 150   

input_queue = queue.Queue()
audio_buffer = queue.Queue(maxsize=MAX_BUFFER_SIZE)
is_app_running = True


def input_listener():
    """Constantly listens for keyboard input."""
    while is_app_running:
        try:
            cmd = input()
            input_queue.put(cmd)
        except EOFError:
            break


def receive_audio_data(conn, song_state):
    """Network thread: downloads audio and handles the skipping logic perfectly."""
    print("[Network] Audio receiver thread started.")
    while song_state['active'] and is_app_running:
        
        # If skipping, throw away data until EOF
        if song_state['skipping']:
            try:
                data = conn.recv(CHUNK)
                if not data or b"---EOF_SONG---" in data:
                    print("[Network] Received EOF marker from server. Skip complete.")
                    song_state['active'] = False
                    break
                continue
            except Exception as e:
                print(f"\n[Network] Connection lost during skip: {e}")
                song_state['active'] = False
                break

        # Normal operation: buffer is full
        if audio_buffer.full():
            time.sleep(0.05)
            continue
            
        # Normal operation: receive and store data
        try:
            data = conn.recv(CHUNK)
            if not data:
                print("\n[Network] Server disconnected.")
                song_state['active'] = False
                break
                
            if b"---EOF_SONG---" in data:
                print("\n[Network] Song ended naturally.")
                idx = data.find(b"---EOF_SONG---")
                if idx > 0: 
                    audio_buffer.put(data[:idx])
                song_state['active'] = False
                break
                
            audio_buffer.put(data)
        except Exception as e:
            print(f"\n[Network] Error: {e}")
            song_state['active'] = False
            break
            
    print("[Network] Audio receiver thread stopped.")


def start_client():
    global is_app_running
    
    threading.Thread(target=input_listener, daemon=True).start()

    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    conn = context.wrap_socket(sock)

    try:
        conn.connect((HOST, PORT))
        print("Connected securely to streaming server.")

        while is_app_running:
            print("\nWaiting for menu from server...")
            
            menu_data = b""
            while b"---MENU_END---" not in menu_data:
                chunk = conn.recv(4096)
                if not chunk: 
                    raise ConnectionError("Server disconnected while waiting for menu.")
                menu_data += chunk
                
            menu_text = menu_data.decode().replace("---MENU_START---\n", "").replace("---MENU_END---\n", "")
            print("\n" + "="*40)
            print(menu_text)
            print("="*40)
            print("Type a song number, or 'q' to quit application:")

            while input_queue.empty() and is_app_running:
                time.sleep(0.1)
            
            if not is_app_running: break
            choice = input_queue.get().strip().lower()
            
            if choice == 'q':
                print("Quitting application...")
                break

            print(f"[System] Sending choice: {choice}")
            conn.sendall(f"CMD:CHOICE:{choice}\n".encode())

            header = b""
            while not header.endswith(b"\n"):
                header += conn.recv(1)
            sample_rate, channels, sample_width = map(int, header.decode().strip().split(","))
            print(f"[System] Audio format received: {sample_rate}Hz, {channels}ch")

            p = pyaudio.PyAudio()
            stream = p.open(
                format=p.get_format_from_width(sample_width),
                channels=channels,
                rate=sample_rate,
                output=True
            )

            with audio_buffer.mutex:
                audio_buffer.queue.clear()
            
            song_state = {'active': True, 'paused': False, 'skipping': False}
            current_qos = "HEALTHY"
            last_qos_time = time.time()
            
            print("\n>>> Streaming started!")
            print(">>> Controls: [p] Pause/Play | [n] Next Song | [q] Quit\n")

            threading.Thread(target=receive_audio_data, args=(conn, song_state), daemon=True).start()

            # The loop cleanly checks if we are active. If we skip, it immediately drops out.
            while (song_state['active'] or (not audio_buffer.empty() and not song_state['skipping'])) and is_app_running:
                
                while not input_queue.empty():
                    cmd = input_queue.get().strip().lower()
                    if cmd == 'p':
                        song_state['paused'] = not song_state['paused']
                        print(f"[System] {'PAUSED' if song_state['paused'] else 'RESUMED'}")
                    elif cmd == 'n':
                        print("\n[System] Skipping to next song... Clearing network pipe.")
                        song_state['skipping'] = True 
                        song_state['paused'] = False # Force unpause to prevent the loop from hanging
                        with audio_buffer.mutex:
                            audio_buffer.queue.clear() 
                        conn.sendall(b"CMD:NEXT\n")
                    elif cmd == 'q':
                        print("[System] Quitting requested...")
                        is_app_running = False
                
                if not song_state['paused'] and not song_state['skipping'] and not audio_buffer.empty():
                    data = audio_buffer.get()
                    stream.write(data)
                else:
                    time.sleep(0.05) 
                
                now = time.time()
                if now - last_qos_time > 0.5 and not song_state['skipping']:
                    q_size = audio_buffer.qsize()
                    if q_size < LOW_WATERMARK and current_qos != "STARVING":
                        print("[QoS] Buffer running low! Requesting burst from server.")
                        conn.sendall(b"QOS:BUFFER_STARVING\n")
                        current_qos = "STARVING"
                    elif q_size > HIGH_WATERMARK and current_qos != "HEALTHY":
                        print("[QoS] Buffer full. Requesting normal pacing.")
                        conn.sendall(b"QOS:BUFFER_HEALTHY\n")
                        current_qos = "HEALTHY"
                    last_qos_time = now

            print("[Audio] Closing PyAudio stream.")
            stream.stop_stream()
            stream.close()
            p.terminate()

    except Exception as e:
        print(f"\n[Fatal Error] Connection ended: {e}")
    finally:
        is_app_running = False
        conn.close()
        print("[System] Client shut down cleanly.")

if __name__ == "__main__":
    start_client()