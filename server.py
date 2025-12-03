import socket
import threading

HOST = "0.0.0.0"  # listen on all interfaces
PORT = 5555

clients = []
clients_lock = threading.Lock()
next_player_id = 1
id_lock = threading.Lock()


def broadcast(message: bytes, exclude=None):
    """Send a message to all connected clients."""
    dead_clients = []
    with clients_lock:
        for c in clients:
            if c is exclude:
                continue
            try:
                c.sendall(message)
            except OSError:
                dead_clients.append(c)

        for dc in dead_clients:
            if dc in clients:
                clients.remove(dc)


def handle_client(conn: socket.socket, addr, player_id: int):
    print(f"[+] Player {player_id} connected from {addr}")
    buffer = ""

    try:
        # tell the client its ID
        conn.sendall(f"ID {player_id}\n".encode("utf-8"))

        while True:
            data = conn.recv(1024)
            if not data:
                break

            buffer += data.decode("utf-8")
            while "\n" in buffer:
                line, buffer = buffer.split("\n", 1)
                line = line.strip()
                if not line:
                    continue

                # simply rebroadcast everything
                broadcast((line + "\n").encode("utf-8"), exclude=None)

    finally:
        print(f"[-] Player {player_id} disconnected")
        with clients_lock:
            if conn in clients:
                clients.remove(conn)
        conn.close()


def main():
    global next_player_id

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((HOST, PORT))
        s.listen()
        print(f"[SERVER] Listening on {HOST}:{PORT}")

        while True:
            conn, addr = s.accept()

            with id_lock:
                player_id = next_player_id
                next_player_id += 1

            with clients_lock:
                clients.append(conn)

            threading.Thread(
                target=handle_client,
                args=(conn, addr, player_id),
                daemon=True,
            ).start()


if __name__ == "__main__":
    main()
