"""Безопасный разбор маркеров окружения без eval и сторонних библиотек."""

import ast
import operator
import os
import platform
import re
import sys

TOKEN = re.compile(
    r'''\s*(('[^']*'|"[^"]*")|([A-Za-z_][A-Za-z_0-9]*)'''
    r"|(===|==|!=|<=|>=|~=|<|>|\(|\)))"
)
VERSION_FIELDS = {"python_version", "python_full_version",
                  "implementation_version"}
OPERATORS = {"==": operator.eq, "!=": operator.ne,
             "<": operator.lt, "<=": operator.le,
             ">": operator.gt, ">=": operator.ge}


def environment(extra=""):
    """Сформировать окружение текущего интерпретатора."""
    return {
        "os_name": os.name, "sys_platform": sys.platform,
        "platform_machine": platform.machine(),
        "platform_release": platform.release(),
        "platform_system": platform.system(),
        "platform_version": platform.version(),
        "platform_python_implementation": platform.python_implementation(),
        "python_version": ".".join(platform.python_version_tuple()[:2]),
        "python_full_version": platform.python_version(),
        "implementation_name": sys.implementation.name,
        "implementation_version": platform.python_version(),
        "extra": extra,
    }


def tokens(source):
    """Разбить маркер на токены с проверкой отсутствия пропусков."""
    result = []
    position = 0
    source = source.strip()
    while position < len(source):
        match = TOKEN.match(source, position)
        if not match:
            raise ValueError(f"неподдерживаемый маркер: {source}")
        result.append(next(item for item in match.groups()[1:] if item))
        position = match.end()
    return result


def release(value):
    """Разобрать обычный числовой release, отказав для сложных PEP 440."""
    if not re.fullmatch(r"\d+(?:\.\d+)*", value):
        raise ValueError(f"сложная версия в маркере не поддержана: {value}")
    return tuple(int(part) for part in value.split("."))


def compare(left, op, right, version=False):
    """Сравнить строки либо числовые версии маркеров окружения."""
    if op == "in":
        return left in right
    if op == "not in":
        return left not in right
    if op == "===":
        return left == right
    if version:
        if right.endswith(".*") and op in {"==", "!="}:
            equal = release(left)[:len(release(right[:-2]))] == release(
                right[:-2])
            return equal if op == "==" else not equal
        first, second = release(left), release(right)
        if op == "~=":
            if len(second) < 2:
                raise ValueError("~= требует минимум две компоненты версии")
            return first >= second and first[:len(second)-1] == second[:-1]
        size = max(len(first), len(second))
        left = first + (0,) * (size - len(first))
        right = second + (0,) * (size - len(second))
    if op not in OPERATORS:
        raise ValueError(f"оператор маркера не поддержан: {op}")
    return OPERATORS[op](left, right)


class MarkerParser:
    """Рекурсивный разбор выражения маркера; обход графа не рекурсивен."""

    def __init__(self, source, values):
        """Сохранить токены и значения переменных."""
        self.items = tokens(source)
        self.position = 0
        self.values = values

    def peek(self):
        """Вернуть текущий токен либо None."""
        if self.position == len(self.items):
            return None
        return self.items[self.position]

    def take(self):
        """Считать следующий токен."""
        value = self.peek()
        if value is None:
            raise ValueError("неожиданный конец маркера")
        self.position += 1
        return value

    def value(self):
        """Разобрать строку или известную переменную."""
        value = self.take()
        if value.startswith(("'", '"')):
            return ast.literal_eval(value), False
        if value not in self.values:
            raise ValueError(f"неизвестная переменная маркера: {value}")
        return self.values[value], value in VERSION_FIELDS

    def atom(self):
        """Разобрать скобки либо одно сравнение."""
        if self.peek() == "(":
            self.take()
            value = self.expression()
            if self.take() != ")":
                raise ValueError("ожидается закрывающая скобка маркера")
            return value
        left, left_version = self.value()
        op = self.take()
        if op == "not":
            if self.take() != "in":
                raise ValueError("ожидается not in")
            op = "not in"
        right, right_version = self.value()
        return compare(left, op, right, left_version or right_version)

    def conjunction(self):
        """Разобрать and с приоритетом выше or."""
        result = self.atom()
        while self.peek() == "and":
            self.take()
            operand = self.atom()
            result = result and operand
        return result

    def expression(self):
        """Разобрать or; всегда читать обе стороны выражения."""
        result = self.conjunction()
        while self.peek() == "or":
            self.take()
            operand = self.conjunction()
            result = result or operand
        return result

    def evaluate(self):
        """Проверить полное потребление выражения."""
        result = self.expression()
        if self.peek() is not None:
            raise ValueError(f"лишний токен маркера: {self.peek()}")
        return result


def active(source, extras=frozenset(), values=None):
    """Зависимость активна для базы или хотя бы одного запрошенного extra."""
    if not source:
        return True
    base = environment() if values is None else dict(values)
    return any(MarkerParser(source, dict(base, extra=extra)).evaluate()
               for extra in {"", *extras})
