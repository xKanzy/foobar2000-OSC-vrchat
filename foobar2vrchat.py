#!/usr/bin/env python3
import requests
import time
import argparse
import sys
import json
import os
import configparser
from pythonosc import udp_client

# Путь к файлу конфигурации
CONFIG_DIR = os.path.expanduser("~/.config/foobar2vrchat")
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.ini")

def format_time(seconds):
    """Форматирует секунды в MM:SS или HH:MM:SS при необходимости."""
    if seconds < 0:
        return "0:00"
    minutes = int(seconds // 60)
    secs = int(seconds % 60)
    if minutes >= 60:
        hours = minutes // 60
        minutes = minutes % 60
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"

def make_progress_bar(current, total, width=12, style='block'):
    """Создаёт прогресс-бар разных стилей."""
    if total <= 0:
        return ""
    percent = current / total
    filled = int(round(percent * width))

    if style == 'block':
        filled_char = '█'
        empty_char = '░'
        bar = filled_char * filled + empty_char * (width - filled)
        return f"[{bar}]"
    elif style == 'arrow':
        if filled > 0 and filled < width:
            bar = '=' * (filled - 1) + '>' + ' ' * (width - filled)
        else:
            bar = '=' * filled + ' ' * (width - filled)
        return f"[{bar}]"
    elif style == 'dot':
        filled_char = '●'
        empty_char = '○'
        bar = filled_char * filled + empty_char * (width - filled)
        return f"[{bar}]"
    elif style == 'rect':
        filled_char = '▰'
        empty_char = '▱'
        bar = filled_char * filled + empty_char * (width - filled)
        return f"[{bar}]"
    elif style == 'percent':
        return f"({int(percent * 100)}%)"
    else:
        # fallback
        filled_char = '█'
        empty_char = '░'
        bar = filled_char * filled + empty_char * (width - filled)
        return f"[{bar}]"

def get_progress_style_from_user():
    """Интерактивный выбор стиля прогресс-бара."""
    styles = {
        '1': ('block', 'Классический (█░)'),
        '2': ('arrow', 'Стрелочный (=====>   )'),
        '3': ('dot', 'Точечный (●●●○○○)'),
        '4': ('rect', 'Прямоугольный (▰▰▱▱)'),
        '5': ('percent', 'Процентный (42%)'),
    }
    print("\nВыберите стиль прогресс-бара:")
    for key, (_, desc) in styles.items():
        print(f"  {key}. {desc}")
    print()
    while True:
        choice = input("Ваш выбор (1-5): ").strip()
        if choice in styles:
            style_name = styles[choice][0]
            # Сохраняем в конфиг
            config = configparser.ConfigParser()
            config['Settings'] = {'progress_style': style_name}
            os.makedirs(CONFIG_DIR, exist_ok=True)
            with open(CONFIG_FILE, 'w') as f:
                config.write(f)
            print(f"Стиль '{style_name}' сохранён в {CONFIG_FILE}")
            return style_name
        else:
            print("Неверный выбор. Пожалуйста, введите число от 1 до 5.")

def load_config():
    """Загружает сохранённые настройки."""
    config = configparser.ConfigParser()
    if os.path.exists(CONFIG_FILE):
        config.read(CONFIG_FILE)
        if 'Settings' in config and 'progress_style' in config['Settings']:
            return config['Settings']['progress_style']
    return None

def main():
    parser = argparse.ArgumentParser(description='Send foobar2000 info to VRChat chat via OSC with progress bar')
    parser.add_argument('--api-url', default='http://127.0.0.1:5353/api/query?player=true&trcolumns=%25artist%25,%25title%25',
                        help='Beefweb API URL')
    parser.add_argument('--osc-ip', default='127.0.0.1', help='OSC target IP')
    parser.add_argument('--osc-port', type=int, default=9000, help='OSC target port')
    parser.add_argument('--poll-interval', type=float, default=1.0, help='Poll API every N seconds')
    parser.add_argument('--update-interval', type=float, default=2.0, help='Update chat message every N seconds')
    parser.add_argument('--chat-prefix', default='🎵 ', help='Prefix for playing track')
    parser.add_argument('--paused-prefix', default='⏸️ ', help='Prefix for paused state')
    parser.add_argument('--stopped-prefix', default='⏹️ ', help='Prefix for stopped state')
    parser.add_argument('--progress-bar-width', type=int, default=12, help='Width of progress bar')
    parser.add_argument('--progress-style', choices=['block', 'arrow', 'dot', 'rect', 'percent'],
                        help='Progress bar style (overrides saved config)')
    parser.add_argument('--show-progress-bar', action='store_true', default=True, help='Show progress bar')
    parser.add_argument('--debug', action='store_true', help='Print debug info')
    args = parser.parse_args()

    # Определяем стиль: приоритет у аргумента командной строки, затем у сохранённого, иначе запрашиваем у пользователя
    if args.progress_style:
        progress_style = args.progress_style
    else:
        saved_style = load_config()
        if saved_style:
            progress_style = saved_style
        else:
            progress_style = get_progress_style_from_user()

    osc_client = udp_client.SimpleUDPClient(args.osc_ip, args.osc_port)

    def send_chat_message(text):
        """Отправляет сообщение в чат VRChat."""
        osc_client.send_message("/chatbox/input", [text, True])
        if args.debug:
            print(f"[CHAT] {text}")

    prev_track_key = None
    last_update_time = 0
    current_state = None
    last_state = None

    print(f"Мониторинг foobar2000 (опрос каждые {args.poll_interval} сек, обновление чата каждые {args.update_interval} сек)")
    print(f"OSC отправка на {args.osc_ip}:{args.osc_port}")
    print(f"Стиль прогресс-бара: {progress_style}")

    while True:
        try:
            resp = requests.get(args.api_url, timeout=5)
            resp.raise_for_status()
            data = resp.json()

            player = data.get('player', {})
            playback_state = player.get('playbackState', 'stopped')
            active_item = player.get('activeItem', {})

            columns = active_item.get('columns', [])
            if len(columns) >= 2:
                artist = columns[0]
                title = columns[1]
            else:
                item = player.get('item', {})
                artist = item.get('artist', '')
                title = item.get('title', '')
                if not artist and not title:
                    artist = ', '.join(item.get('artists', []))
                    title = item.get('name', '')

            duration = active_item.get('duration', 0)
            position = active_item.get('position', 0)

            track_key = f"{artist}|{title}|{duration}"

            now = time.time()
            send = False
            message = None

            if playback_state == 'playing':
                time_str = f"{format_time(position)}/{format_time(duration)}" if duration > 0 else ""
                progress_bar = make_progress_bar(position, duration, args.progress_bar_width, progress_style) if args.show_progress_bar and duration > 0 else ""
                track_str = f"{artist} - {title}" if artist and title else (artist or title)
                if track_str:
                    if progress_bar and time_str:
                        message = f"{args.chat_prefix}{track_str} {progress_bar} {time_str}"
                    elif progress_bar:
                        message = f"{args.chat_prefix}{track_str} {progress_bar}"
                    elif time_str:
                        message = f"{args.chat_prefix}{track_str} {time_str}"
                    else:
                        message = f"{args.chat_prefix}{track_str}"
                else:
                    message = None

            elif playback_state == 'paused':
                track_str = f"{artist} - {title}" if artist and title else (artist or title)
                if track_str:
                    time_str = f"{format_time(position)}/{format_time(duration)}" if duration > 0 else ""
                    progress_bar = make_progress_bar(position, duration, args.progress_bar_width, progress_style) if args.show_progress_bar and duration > 0 else ""
                    if progress_bar and time_str:
                        message = f"{args.paused_prefix}{track_str} {progress_bar} {time_str}"
                    elif progress_bar:
                        message = f"{args.paused_prefix}{track_str} {progress_bar}"
                    elif time_str:
                        message = f"{args.paused_prefix}{track_str} {time_str}"
                    else:
                        message = f"{args.paused_prefix}{track_str}"
                else:
                    message = None
            else:  # stopped
                message = f"{args.stopped_prefix}Воспроизведение остановлено"

            if message is None:
                prev_track_key = None
                current_state = playback_state
                if args.debug:
                    print("Нет данных о треке")
            else:
                track_changed = (track_key != prev_track_key)
                state_changed = (playback_state != current_state)

                if track_changed or state_changed:
                    send = True
                    prev_track_key = track_key
                    current_state = playback_state
                    last_update_time = now
                elif playback_state == 'playing':
                    if now - last_update_time >= args.update_interval:
                        send = True
                        last_update_time = now
                elif playback_state == 'paused':
                    # Для паузы можно тоже обновлять, но позиция не меняется, поэтому можно отключить
                    # if now - last_update_time >= args.update_interval:
                    #     send = True
                    #     last_update_time = now
                    pass

                if send:
                    send_chat_message(message)
                    if args.debug:
                        print(f"Отправлено: {message}")

            if args.debug and not send:
                if track_key != prev_track_key or playback_state != current_state:
                    print(f"[DEBUG] track_key={track_key}, prev={prev_track_key}, state={playback_state}")

        except requests.exceptions.RequestException as e:
            print(f"Ошибка подключения: {e}", file=sys.stderr)
        except json.JSONDecodeError as e:
            print(f"Ошибка парсинга JSON: {e}", file=sys.stderr)
        except Exception as e:
            print(f"Неожиданная ошибка: {e}", file=sys.stderr)

        time.sleep(args.poll_interval)

if __name__ == '__main__':
    main()