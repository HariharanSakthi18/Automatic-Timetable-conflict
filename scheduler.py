"""All DSA logic. Times are minutes after midnight."""


def merge_sort(items):  # O(n log n)
    if len(items) < 2:
        return items[:]
    mid = len(items) // 2
    left, right = merge_sort(items[:mid]), merge_sort(items[mid:])
    out, i, j = [], 0, 0
    while i < len(left) and j < len(right):
        if left[i]["start"] <= right[j]["start"]:
            out.append(left[i])
            i += 1
        else:
            out.append(right[j])
            j += 1
    return out + left[i:] + right[j:]


def group_by_day(classes):  # hash map: day -> list of classes
    days = {}
    for c in classes:
        days.setdefault(c["day"], []).append(c)
    return days


def shared(a, b):
    names = {"faculty": "faculty", "room": "room", "cls": "class"}
    return [label for key, label in names.items() if a[key].lower() == b[key].lower()]


def find_conflicts(classes):
    found = []
    for day_list in group_by_day(classes).values():
        s = merge_sort(day_list)
        for i, a in enumerate(s):
            j = i + 1
            # only classes starting before 'a' ends can overlap it
            while j < len(s) and s[j]["start"] < a["end"]:
                why = shared(a, s[j])
                if why:
                    found.append((a, s[j], why))
                j += 1
    return found


def free_slot(classes, c):
    """Earliest clash-free start between 09:00 and 17:00 on the same day."""
    length = c["end"] - c["start"]
    others = [x for x in classes if x is not c]
    for start in range(540, 1020 - length + 1, 15):
        end = start + length
        clash = any(x["day"] == c["day"] and start < x["end"] and x["start"] < end
                    and shared(x, c) for x in others)
        if not clash:
            return start
    return None
