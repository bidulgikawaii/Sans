import math


def parse_network_int(value, default, field):
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError) as error:
        print(f"[네트워크 형식 오류] {field}: {error}")
        return default


def parse_network_float(value, default, field):
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as error:
        print(f"[네트워크 형식 오류] {field}: {error}")
        return default
    if not math.isfinite(result):
        print(f"[네트워크 형식 오류] {field}: 유한한 숫자가 아닙니다.")
        return default
    return result
