def parse_log_line(line):
    line = line.strip()
    if not line:
        return None
    p = line.split(" ")
    if len(p) < 4:
        return None
    ts = p[0] + " " + p[1]
    level = p[2]
    rest = " ".join(p[3:])
    if ":" not in rest:
        return None
    src, msg = rest.split(":", 1)
    return {"timestamp": ts, "level": level, "source": src.strip(), "message": msg.strip()}