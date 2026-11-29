"""Opaque JSON equality: preserve value types, array order and decimal representation."""
import decimal

def exact(left, right):
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(exact(left[k], right[k]) for k in left)
    if isinstance(left, list):
        return len(left) == len(right) and all(exact(a, b) for a, b in zip(left, right))
    if isinstance(left, decimal.Decimal):
        return left.as_tuple() == right.as_tuple()
    return left == right

