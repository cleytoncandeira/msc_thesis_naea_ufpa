import unicodedata

codes = [f"{p}.{j}" for p, n in enumerate([3, 5, 4, 5, 11], 1) for j in range(1, n + 1)]


def norm(s):
    return " ".join(
        unicodedata.normalize("NFKD", s.lower())
        .encode("ascii", "ignore")
        .decode()
        .split()
    )


def fold(s):
    return (
        "".join(
            c
            for c in unicodedata.normalize("NFD", s.lower())
            if not unicodedata.combining(c)
        )
        .replace("‐", "-")
        .replace("–", "-")
    )
