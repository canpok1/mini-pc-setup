#!/usr/bin/python3
"""受け取りフォルダの1回ぶんを、指示ファイル（changes.yml）のとおりに data/ へ反映する（ADR 0015）。

mini-pc-setup の tasks/auto-diary.yml が /usr/local/sbin/auto-diary-apply に置く。ここを直接編集しない。
auto-diary-pull が、ドライブから写した1回ぶんのフォルダを渡して呼ぶ。

    auto-diary-apply <1回ぶんのフォルダ> <data/> <ゴミ箱のフォルダ>

先にすべての指示を確かめ、1つでもおかしければ何もせずに終わる（全か無か）。
結果は1行ずつ標準出力へ書く。終了コードは 0 が反映した、2 が見送った（理由を出力）。
消したものと、上書き・追記の前のものは <ゴミ箱>/<日時>-<まとまり>/ に元のパスで残す。
"""

import os
import re
import shutil
import sys
import time

import yaml

CHANGES = "changes.yml"
# 日記の種類のフォルダ名（data/ 直下）。取り込みの .done 方式と同じ決まり
KIND = re.compile(r"^[a-z0-9][a-z0-9-]*$")
# 操作ごとに、ファイルを参照する（from）か、移した先（to）を持つか
OPS = {
    "add": {"src": True, "to": True},
    "replace": {"src": True, "to": True},
    "append": {"src": True, "to": True},
    "delete": {"src": False, "to": False},
    "move": {"src": False, "to": True},
}


class Invalid(Exception):
    pass


def clean(path, where):
    """相対パスを正規化して返す。外へ出るもの・絶対パスは拒む"""
    if not isinstance(path, str) or not path.strip():
        raise Invalid(f"{where} が空か文字列ではない")
    if path.startswith("/") or "\\" in path:
        raise Invalid(f"{where} は相対パスで / 区切りにする: {path}")
    parts = [p for p in path.strip().split("/") if p not in ("", ".")]
    if not parts or ".." in parts:
        raise Invalid(f"{where} に .. は使えない: {path}")
    return "/".join(parts)


def data_path(path, where):
    """data/ の中のパス。<種類>/<1つ以上> の形だけを許す（種類のフォルダごとは扱わない）"""
    p = clean(path, where)
    parts = p.split("/")
    if len(parts) < 2:
        raise Invalid(f"{where} は <日記の種類>/... の形にする（種類のフォルダごとは扱えない）: {path}")
    if not KIND.match(parts[0]):
        raise Invalid(f"{where} の日記の種類は英小文字・数字・ハイフンにする: {path}")
    return p


class Tree:
    """data/ のファイルとフォルダを、指示を順に当てたつもりで追う"""

    def __init__(self, root):
        self.files = set()
        for d, _, names in os.walk(root):
            rel = os.path.relpath(d, root)
            for n in names:
                self.files.add(n if rel == "." else f"{rel}/{n}")

    def is_file(self, p):
        return p in self.files

    def is_dir(self, p):
        return any(f.startswith(p + "/") for f in self.files)

    def exists(self, p):
        return self.is_file(p) or self.is_dir(p)

    def under(self, p):
        return {f for f in self.files if f == p or f.startswith(p + "/")}

    def blocked_by_file(self, p):
        """p の途中のフォルダにあたる名前がファイルとしてあるか"""
        parts = p.split("/")
        return any("/".join(parts[:i]) in self.files for i in range(1, len(parts)))


def load(batch):
    with open(os.path.join(batch, CHANGES), encoding="utf-8") as f:
        try:
            changes = yaml.safe_load(f)
        except yaml.YAMLError as e:
            raise Invalid(f"{CHANGES} が YAML として読めない: {e}".replace("\n", " "))
    if not isinstance(changes, list) or not changes:
        raise Invalid(f"{CHANGES} は指示の並び（- で始まる項目）にする")
    return changes


def check(batch, data, changes):
    """指示を確かめ、反映の手順（操作, 元, 先）の並びを返す"""
    tree = Tree(data)
    steps = []
    for i, item in enumerate(changes, 1):
        at = f"{i} 番目の指示"
        if not isinstance(item, dict):
            raise Invalid(f"{at}が「操作: パス」の形ではない")
        ops = [k for k in item if k in OPS]
        if len(ops) != 1:
            raise Invalid(f"{at}には add・replace・append・delete・move のどれか1つを書く")
        op = ops[0]
        rule = OPS[op]
        extra = set(item) - {op} - ({"to"} if rule["to"] else set())
        if extra:
            raise Invalid(f"{at}（{op}）に使えない項目がある: {', '.join(sorted(map(str, extra)))}")
        if rule["to"] and "to" not in item:
            raise Invalid(f"{at}（{op}）に to が無い")

        if rule["src"]:
            src = clean(item[op], f"{at}の {op}")
            if src == CHANGES or not os.path.isfile(os.path.join(batch, src)) or os.path.islink(os.path.join(batch, src)):
                raise Invalid(f"{at}: 参照するファイルが1回ぶんのフォルダに無い: {src}")
        else:
            src = data_path(item[op], f"{at}の {op}")
        to = data_path(item["to"], f"{at}の to") if rule["to"] else None

        if op == "add":
            if tree.exists(to):
                raise Invalid(f"{at}: すでにある（上書きは replace）: {to}")
            if tree.blocked_by_file(to):
                raise Invalid(f"{at}: 途中のフォルダと同じ名前のファイルがある: {to}")
            tree.files.add(to)
        elif op in ("replace", "append"):
            if not tree.is_file(to):
                raise Invalid(f"{at}: 書き換えるファイルが無い（新しく置くなら add）: {to}")
        elif op == "delete":
            if not tree.exists(src):
                raise Invalid(f"{at}: 消すものが無い: {src}")
            tree.files -= tree.under(src)
        elif op == "move":
            if not tree.exists(src):
                raise Invalid(f"{at}: 移すものが無い: {src}")
            if to == src or to.startswith(src + "/"):
                raise Invalid(f"{at}: 自分の中へは移せない: {src} → {to}")
            if tree.exists(to):
                raise Invalid(f"{at}: 移した先にすでにある: {to}")
            if tree.blocked_by_file(to):
                raise Invalid(f"{at}: 途中のフォルダと同じ名前のファイルがある: {to}")
            moved = tree.under(src)
            tree.files -= moved
            tree.files |= {to + f[len(src):] for f in moved}
        steps.append((op, src, to))
    return steps


def keep(data, trash, rel):
    """data/ の rel をゴミ箱へ写す（消す・書き換える前に呼ぶ）"""
    dst = os.path.join(trash, rel)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    src = os.path.join(data, rel)
    if os.path.isdir(src):
        shutil.copytree(src, dst, dirs_exist_ok=True)
    else:
        shutil.copy2(src, dst)


def remove_empty_parents(data, rel):
    """消した・移したあとに空になったフォルダを、種類のフォルダの手前まで片づける"""
    parts = rel.split("/")[:-1]
    while len(parts) > 1:
        d = os.path.join(data, *parts)
        if os.path.isdir(d) and not os.listdir(d):
            os.rmdir(d)
            parts.pop()
        else:
            break


def apply(batch, data, trash, steps):
    out = []
    for op, src, to in steps:
        if op in ("add", "replace"):
            dst = os.path.join(data, to)
            if op == "replace":
                keep(data, trash, to)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copyfile(os.path.join(batch, src), dst)
            out.append(f"{op}: {to}")
        elif op == "append":
            dst = os.path.join(data, to)
            keep(data, trash, to)
            with open(os.path.join(batch, src), "rb") as f:
                body = f.read()
            with open(dst, "rb+") as f:
                f.seek(0, os.SEEK_END)
                if f.tell() > 0:
                    f.seek(-1, os.SEEK_END)
                    if f.read(1) != b"\n":
                        f.write(b"\n")
                f.write(body)
            out.append(f"append: {to}")
        elif op == "delete":
            keep(data, trash, src)
            path = os.path.join(data, src)
            if os.path.isdir(path):
                shutil.rmtree(path)
            else:
                os.remove(path)
            remove_empty_parents(data, src)
            out.append(f"delete: {src}")
        elif op == "move":
            dst = os.path.join(data, to)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            os.rename(os.path.join(data, src), dst)
            remove_empty_parents(data, src)
            out.append(f"move: {src} → {to}")
    return out


def main():
    batch, data, trash_root = sys.argv[1:4]
    name = os.path.basename(os.path.normpath(batch))
    try:
        steps = check(batch, data, load(batch))
    except Invalid as e:
        print(e)
        return 2
    trash = os.path.join(trash_root, time.strftime("%Y%m%d-%H%M%S") + "-" + name)
    for line in apply(batch, data, trash, steps):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
