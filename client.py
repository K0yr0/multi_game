import socket
import threading
import sys
import pygame

# ---------- CONFIG ----------
DEFAULT_HOST = "127.0.0.1"   # you type real IP in the game
PORT = 5555

WIDTH, HEIGHT = 800, 600
PLAYER_SIZE = 30
PLAYER_SPEED = 4
MAX_HP = 3  # max hearts per player

# ---------- GLOBAL STATE ----------
players_pos = {}    # player_id -> [x, y]
players_name = {}   # player_id -> "Name"
players_hp = {}     # player_id -> hp (0..MAX_HP)
players_lock = threading.Lock()

bullets = []        # list of dicts: {"x","y","dx","dy","owner"}
bullets_lock = threading.Lock()

hearts = []         # list of dicts: {"id","x","y"}
hearts_lock = threading.Lock()
next_heart_id = 1

chat_messages = []  # list of strings
MAX_CHAT_LINES = 6

player_id = None
sock = None
player_name = ""
font = None
small_font = None

typing_chat = False
chat_input = ""
game_over = False  # local player is out of hearts


# ---------- HELPERS ----------
def get_color_for_id(pid: int):
    palette = [
        (255, 0, 0),
        (0, 255, 0),
        (0, 0, 255),
        (255, 255, 0),
        (255, 0, 255),
        (0, 255, 255),
        (255, 128, 0),
        (128, 0, 255),
    ]
    return palette[(pid - 1) % len(palette)]


def add_chat_line(text: str):
    global chat_messages
    chat_messages.append(text)
    if len(chat_messages) > MAX_CHAT_LINES:
        chat_messages = chat_messages[-MAX_CHAT_LINES:]


def send_line(text: str):
    try:
        sock.sendall((text + "\n").encode("utf-8"))
    except OSError:
        print("[CLIENT] Lost connection to server")
        pygame.quit()
        sys.exit(0)


def pygame_text_input(screen, prompt, font_obj, default=""):
    """Simple text input screen in pygame."""
    text = default
    clock = pygame.time.Clock()

    while True:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                pygame.quit()
                sys.exit(0)
            elif event.type == pygame.KEYDOWN:
                if event.key == pygame.K_RETURN:
                    return text.strip()
                elif event.key == pygame.K_BACKSPACE:
                    text = text[:-1]
                else:
                    if event.unicode.isprintable() and len(text) < 30:
                        text += event.unicode

        screen.fill((20, 20, 20))
        prompt_surf = font_obj.render(prompt, True, (255, 255, 255))
        text_surf = font_obj.render(text + "|", True, (255, 255, 0))

        screen.blit(
            prompt_surf,
            (WIDTH // 2 - prompt_surf.get_width() // 2, HEIGHT // 2 - 40),
        )
        screen.blit(
            text_surf,
            (WIDTH // 2 - text_surf.get_width() // 2, HEIGHT // 2 + 10),
        )

        pygame.display.flip()
        clock.tick(30)


def recv_thread():
    global player_id, next_heart_id, game_over
    buffer = ""

    try:
        while True:
            data = sock.recv(1024)
            if not data:
                print("[CLIENT] Disconnected from server")
                pygame.quit()
                sys.exit(0)

            buffer += data.decode("utf-8")
            while "\n" in buffer:
                line, buffer = buffer.split("\n", 1)
                line = line.strip()
                if not line:
                    continue

                # parse commands
                if line.startswith("ID "):
                    # "ID <player_id>"
                    _, pid_str = line.split()
                    player_id = int(pid_str)

                    with players_lock:
                        players_pos[player_id] = [WIDTH // 2, HEIGHT // 2]
                        players_hp[player_id] = MAX_HP

                elif line.startswith("POS "):
                    # "POS <id> <x> <y>"
                    parts = line.split()
                    if len(parts) == 4:
                        pid = int(parts[1])
                        x = int(parts[2])
                        y = int(parts[3])
                        with players_lock:
                            if pid not in players_hp:
                                players_hp[pid] = MAX_HP
                            players_pos[pid] = [x, y]

                elif line.startswith("NAME "):
                    # "NAME <id> <name...>"
                    parts = line.split(" ", 2)
                    if len(parts) == 3:
                        pid = int(parts[1])
                        name = parts[2]
                        with players_lock:
                            players_name[pid] = name
                            if pid not in players_hp:
                                players_hp[pid] = MAX_HP

                elif line.startswith("SHOT "):
                    # "SHOT <pid> <x> <y> <dx> <dy>"
                    parts = line.split()
                    if len(parts) == 6:
                        pid = int(parts[1])
                        x = float(parts[2])
                        y = float(parts[3])
                        dx = float(parts[4])
                        dy = float(parts[5])
                        with bullets_lock:
                            bullets.append(
                                {"x": x, "y": y, "dx": dx, "dy": dy, "owner": pid}
                            )

                elif line.startswith("CHAT "):
                    # "CHAT <pid> <message...>"
                    parts = line.split(" ", 2)
                    if len(parts) == 3:
                        pid = int(parts[1])
                        msg = parts[2]
                        with players_lock:
                            name = players_name.get(pid, f"Player{pid}")
                        add_chat_line(f"{name}: {msg}")

                elif line.startswith("HP "):
                    # "HP <pid> <hp>"
                    parts = line.split()
                    if len(parts) == 3:
                        pid = int(parts[1])
                        hp = int(parts[2])
                        with players_lock:
                            players_hp[pid] = hp
                        if pid == player_id and hp <= 0:
                            game_over = True

                elif line.startswith("HSPAWN "):
                    # "HSPAWN <id> <x> <y>"
                    parts = line.split()
                    if len(parts) == 4:
                        hid = int(parts[1])
                        x = float(parts[2])
                        y = float(parts[3])
                        with hearts_lock:
                            # avoid duplicates
                            if not any(h["id"] == hid for h in hearts):
                                hearts.append({"id": hid, "x": x, "y": y})
                        # keep next_heart_id ahead locally
                        if hid >= next_heart_id:
                            next_heart_id = hid + 1

                elif line.startswith("HPICK "):
                    # "HPICK <pid> <heart_id>"
                    parts = line.split()
                    if len(parts) == 3:
                        pid = int(parts[1])
                        hid = int(parts[2])
                        # remove heart
                        with hearts_lock:
                            hearts[:] = [h for h in hearts if h["id"] != hid]
    except OSError:
        pass


# ---------- MAIN ----------
def main():
    global sock, player_id, player_name, font, small_font
    global typing_chat, chat_input, next_heart_id, game_over

    # --- init pygame and basic fonts ---
    pygame.init()
    screen = pygame.display.set_mode((WIDTH, HEIGHT))
    pygame.display.set_caption("Multiplayer Setup")
    font = pygame.font.SysFont(None, 24)
    small_font = pygame.font.SysFont(None, 18)
    menu_font = pygame.font.SysFont(None, 32)

    # --- ask for server IP & name in-game ---
    server_host = pygame_text_input(
        screen,
        f"Enter Server IP (default: {DEFAULT_HOST})",
        menu_font,
        DEFAULT_HOST,
    )
    if not server_host:
        server_host = DEFAULT_HOST

    player_name = pygame_text_input(
        screen,
        "Enter Your Name:",
        menu_font,
        "",
    )
    if not player_name:
        player_name = "Player"

    # --- connect to server ---
    sock_obj = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock_obj.connect((server_host, PORT))
    print(f"[CLIENT] Connected to {server_host}:{PORT}")

    # assign to global
    global sock
    sock = sock_obj

    # start receiver
    threading.Thread(target=recv_thread, daemon=True).start()

    clock = pygame.time.Clock()

    # wait for ID from server
    while player_id is None:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                pygame.quit()
                sys.exit(0)

        screen.fill((20, 20, 20))
        txt = font.render("Connecting to server...", True, (255, 255, 255))
        screen.blit(txt, (WIDTH // 2 - txt.get_width() // 2, HEIGHT // 2))
        pygame.display.flip()
        clock.tick(60)

    # ensure we have HP for ourselves
    with players_lock:
        if player_id not in players_hp:
            players_hp[player_id] = MAX_HP

    # tell others our name
    send_line(f"NAME {player_id} {player_name}")
    add_chat_line(f"*** You joined as {player_name} (id {player_id}) ***")

    # local position
    with players_lock:
        x, y = players_pos.get(player_id, (WIDTH // 2, HEIGHT // 2))

    pygame.display.set_caption("Multiplayer Squares + Hearts + Chat + Bullets")

    last_shot_time = 0
    shot_cooldown_ms = 300

    running = True
    while running:
        dt = clock.tick(60)  # ms since last frame

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                running = False

            elif event.type == pygame.KEYDOWN:
                if game_over:
                    # only allow respawn keys
                    if event.key == pygame.K_r:
                        # respawn in center with full HP
                        with players_lock:
                            x, y = WIDTH // 2, HEIGHT // 2
                            players_pos[player_id] = [x, y]
                            players_hp[player_id] = MAX_HP
                        send_line(f"POS {player_id} {int(x)} {int(y)}")
                        send_line(f"HP {player_id} {MAX_HP}")
                        game_over = False
                    continue

                if typing_chat:
                    if event.key == pygame.K_RETURN:
                        msg = chat_input.strip()
                        if msg:
                            send_line(f"CHAT {player_id} {msg}")
                        chat_input = ""
                        typing_chat = False
                    elif event.key == pygame.K_BACKSPACE:
                        chat_input = chat_input[:-1]
                    else:
                        if event.unicode and len(chat_input) < 80:
                            chat_input += event.unicode
                else:
                    if event.key == pygame.K_RETURN:
                        typing_chat = True
                        chat_input = ""
                    elif event.key == pygame.K_ESCAPE:
                        typing_chat = False
                        chat_input = ""
                    elif event.key == pygame.K_SPACE:
                        now = pygame.time.get_ticks()
                        if now - last_shot_time >= shot_cooldown_ms:
                            last_shot_time = now
                            bx = x + PLAYER_SIZE / 2
                            by = y
                            dx = 0
                            dy = -8
                            send_line(f"SHOT {player_id} {bx} {by} {dx} {dy}")
                            # add instantly locally
                            with bullets_lock:
                                bullets.append(
                                    {
                                        "x": bx,
                                        "y": by,
                                        "dx": dx,
                                        "dy": dy,
                                        "owner": player_id,
                                    }
                                )

        # movement (if not typing chat and not dead)
        keys = pygame.key.get_pressed()
        if (not typing_chat) and (not game_over):
            if keys[pygame.K_a] or keys[pygame.K_LEFT]:
                x -= PLAYER_SPEED
            if keys[pygame.K_d] or keys[pygame.K_RIGHT]:
                x += PLAYER_SPEED
            if keys[pygame.K_w] or keys[pygame.K_UP]:
                y -= PLAYER_SPEED
            if keys[pygame.K_s] or keys[pygame.K_DOWN]:
                y += PLAYER_SPEED

        # bounds
        x = max(0, min(WIDTH - PLAYER_SIZE, x))
        y = max(0, min(HEIGHT - PLAYER_SIZE, y))

        with players_lock:
            players_pos[player_id] = [x, y]

        # send position (even when dead, so others see you)
        send_line(f"POS {player_id} {int(x)} {int(y)}")

        # update bullets + detect hits (only by bullet owner to avoid duplicates)
        with bullets_lock, players_lock, hearts_lock:
            # move bullets
            for b in bullets:
                b["x"] += b["dx"]
                b["y"] += b["dy"]

            # keep bullets on screen
            bullets[:] = [
                b for b in bullets
                if 0 <= b["x"] <= WIDTH and 0 <= b["y"] <= HEIGHT
            ]

            # check collisions only for bullets we own
            new_bullets = []
            for b in bullets:
                if b["owner"] != player_id:
                    new_bullets.append(b)
                    continue

                bx, by = b["x"], b["y"]
                hit = False
                for pid, (px, py) in players_pos.items():
                    if pid == b["owner"]:
                        continue

                    # simple rectangle collision
                    if (px <= bx <= px + PLAYER_SIZE) and (py <= by <= py + PLAYER_SIZE):
                        current_hp = players_hp.get(pid, MAX_HP)
                        if current_hp > 0:
                            new_hp = max(0, current_hp - 1)
                            players_hp[pid] = new_hp
                            send_line(f"HP {pid} {new_hp}")

                            # spawn heart at victim location (visible to all via HSPAWN)
                            hid = next_heart_id
                            next_heart_id += 1
                            hx = px + PLAYER_SIZE / 2
                            hy = py + PLAYER_SIZE / 2
                            hearts.append({"id": hid, "x": hx, "y": hy})
                            send_line(f"HSPAWN {hid} {hx} {hy}")
                        hit = True
                        break

                if not hit:
                    new_bullets.append(b)

            bullets[:] = new_bullets

            # heart pickup for THIS player (only if alive)
            my_hp = players_hp.get(player_id, MAX_HP)
            px, py = players_pos.get(player_id, (x, y))
            picked_ids = []
            if my_hp > 0:
                for h in hearts:
                    hx, hy = h["x"], h["y"]
                    # check if heart point inside player rect
                    if (px <= hx <= px + PLAYER_SIZE) and (py <= hy <= py + PLAYER_SIZE):
                        if my_hp < MAX_HP:
                            my_hp += 1
                            players_hp[player_id] = my_hp
                            send_line(f"HP {player_id} {my_hp}")
                        picked_ids.append(h["id"])

            if picked_ids:
                # remove locally & broadcast pickups
                hearts[:] = [h for h in hearts if h["id"] not in picked_ids]
                for hid in picked_ids:
                    send_line(f"HPICK {player_id} {hid}")

        # ---------- DRAW ----------
        screen.fill((30, 30, 30))

        # players + names + hearts
        with players_lock:
            for pid, (px, py) in players_pos.items():
                color = get_color_for_id(pid)
                pygame.draw.rect(screen, color, (px, py, PLAYER_SIZE, PLAYER_SIZE))

                name = players_name.get(pid, f"P{pid}")
                name_surf = small_font.render(name, True, (255, 255, 255))
                screen.blit(
                    name_surf,
                    (px + PLAYER_SIZE / 2 - name_surf.get_width() / 2, py - 30),
                )

                # draw hearts (hp) above player
                hp = players_hp.get(pid, MAX_HP)
                for i in range(hp):
                    hx = px + i * 12
                    hy = py - 18
                    pygame.draw.rect(screen, (255, 0, 0), (hx, hy, 10, 10))

        # bullets
        with bullets_lock:
            for b in bullets:
                pygame.draw.circle(
                    screen,
                    (255, 255, 255),
                    (int(b["x"]), int(b["y"])),
                    4,
                )

        # hearts on ground
        with hearts_lock:
            for h in hearts:
                pygame.draw.circle(
                    screen,
                    (255, 0, 0),
                    (int(h["x"]), int(h["y"])),
                    6,
                )

        # chat area
        chat_bg_height = 120
        chat_rect = pygame.Rect(0, HEIGHT - chat_bg_height, WIDTH, chat_bg_height)
        pygame.draw.rect(screen, (10, 10, 10), chat_rect)
        pygame.draw.rect(screen, (80, 80, 80), chat_rect, 1)

        # chat messages
        y_offset = HEIGHT - chat_bg_height + 5
        for msg in chat_messages:
            msg_surf = small_font.render(msg, True, (200, 200, 200))
            screen.blit(msg_surf, (10, y_offset))
            y_offset += msg_surf.get_height() + 2

        # chat prompt / info
        if game_over:
            prompt = "You are out of hearts! Press R to try again."
        elif typing_chat:
            prompt = "> " + chat_input + ("|" if pygame.time.get_ticks() // 500 % 2 else "")
        else:
            prompt = "(Enter = chat, Space = shoot, WASD/arrows = move, hearts = HP)"

        prompt_surf = small_font.render(prompt, True, (255, 255, 0))
        screen.blit(prompt_surf, (10, HEIGHT - 20))

        # if game over, draw a simple overlay
        if game_over:
            overlay = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
            overlay.fill((0, 0, 0, 160))
            screen.blit(overlay, (0, 0))
            go_text = pygame.font.SysFont(None, 48).render(
                "You are out of hearts!", True, (255, 255, 255)
            )
            retry_text = pygame.font.SysFont(None, 32).render(
                "Press R to try again", True, (255, 255, 0)
            )
            screen.blit(
                go_text,
                (WIDTH // 2 - go_text.get_width() // 2, HEIGHT // 2 - 40),
            )
            screen.blit(
                retry_text,
                (WIDTH // 2 - retry_text.get_width() // 2, HEIGHT // 2 + 10),
            )

        pygame.display.flip()

    pygame.quit()
    sys.exit(0)


if __name__ == "__main__":
    main()
