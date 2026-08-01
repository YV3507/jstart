# utils/network/baidu_error_handler.py
"""
百度智能云错误码处理模块

提供统一的错误分类、日志记录，并可选择抛出不可重试异常。
"""

from enum import Enum

from utils.infra.logger import logger
from utils.throttle.throttle import (
    BaiduAuditFailureError,
    BaiduImageInvalidError,
    BaiduParamError,
    BaiduPermissionError,
)


class ErrorCategory(Enum):
    """错误类别，便于各服务按需处理"""
    TOKEN = "token"                 # Token 无效/过期，需要刷新
    RATE_LIMIT = "rate_limit"       # 频率/配额超限，应稍后重试
    PERMISSION = "permission"       # 无权限，需检查控制台配置
    INVALID_IMAGE = "invalid_image" # 图片格式/大小/审核问题
    INVALID_PARAM = "param"         # 请求参数错误
    SERVER = "server"               # 服务器内部错误，可重试
    UNKNOWN = "unknown"             # 未分类错误


def classify_error(error_code, error_msg: str = "") -> tuple[ErrorCategory, str]:
    """
    根据错误码返回错误类别和友好描述。

    Args:
        error_code: API 返回的 error_code 字段（可能为 int 或 str）
        error_msg:  API 返回的 error_msg 字段

    Returns:
        (ErrorCategory, 友好描述字符串)
    """
    code = error_code
    # 统一转字符串比较：百度部分接口的 error_code 以字符串返回（如 "110"），
    # 直接用整数比较会全部落入 UNKNOWN 分支，导致 Token 过期、配额超限等
    # 无法正确分类，token 自动刷新与不可重试判断均失效。
    code_str = str(code) if code is not None else "None"

    # ===== Token 相关 (公共) =====
    if code_str in ("110", "111", "100"):
        return ErrorCategory.TOKEN, f"百度API认证失败 ({error_msg})，请检查API密钥配置"

    # ===== 流控/配额相关 (公共) =====
    if code_str in ("4", "17", "18", "19"):
        return ErrorCategory.RATE_LIMIT, f"百度API调用频率/配额超限 ({error_msg})，请稍后重试"

    # ===== 权限相关 (公共) =====
    if code_str == "6":
        return ErrorCategory.PERMISSION, f"无接口调用权限 ({error_msg})，请检查百度控制台应用配置"

    # ===== 服务器/服务相关 (公共) =====
    if code_str in ("1", "2", "282000"):  # 282000 是内部错误
        return ErrorCategory.SERVER, f"百度服务器错误 ({code_str}: {error_msg})，请稍后重试"

    # ===== 参数/接口错误 (公共) =====
    if code_str in ("3", "216100", "216101", "216102"):
        return ErrorCategory.INVALID_PARAM, f"API调用参数错误 ({code_str}: {error_msg})，请检查请求格式"

    # ===== 图片相关 (服务专有，但多个服务共享) =====
    if code_str == "216200":
        return ErrorCategory.INVALID_IMAGE, "图片为空，请发送有效图片"
    if code_str == "216201":
        return ErrorCategory.INVALID_IMAGE, "图片格式不支持，请使用 PNG/JPG/JPEG/BMP 格式"
    if code_str == "216202" or code_str == "SDK100":
        return ErrorCategory.INVALID_IMAGE, "图片过大，base64编码后不超过4M"
    if code_str == "282107":
        return ErrorCategory.INVALID_IMAGE, "图片内容未通过百度安全审核"

    # ===== 未知错误 =====
    logger.warning(f"未分类的百度错误码: code={code}, msg={error_msg}")
    return ErrorCategory.UNKNOWN, f"百度API未知错误 ({code}: {error_msg})"


def handle_error_response(
    response_data: dict,
    token_manager=None,
    raise_exception: bool = True
) -> tuple[ErrorCategory, str, bool]:
    """
    解析百度API的错误响应，并执行通用处理动作。

    Args:
        response_data: API返回的JSON字典（至少包含 error_code 字段）
        token_manager: 可选的 BaiduTokenManager 实例，用于自动刷新 token
        raise_exception: 是否对确定性错误抛出不可重试异常

    Returns:
        (ErrorCategory, 友好描述, 是否已执行自动处理)

    Raises:
        BaiduAuditFailureError, BaiduImageInvalidError, BaiduPermissionError, BaiduParamError
        当 raise_exception=True 且遇到对应错误类别时抛出。
    """
    err_code = response_data.get("error_code")
    err_msg = response_data.get("error_msg", "")
    category, message = classify_error(err_code, err_msg)

    logger.warning(f"百度API错误: code={err_code}, category={category.value}, msg={err_msg}")

    handled = False
    if category == ErrorCategory.TOKEN and token_manager:
        token_manager._token = None
        logger.info("检测到Token错误，已清空Token缓存，下次调用将自动刷新")
        handled = True

    # 根据错误类别抛出不可重试异常（用于中断重试链）
    if raise_exception:
        if category == ErrorCategory.INVALID_IMAGE:
            if str(err_code) == "282107":
                raise BaiduAuditFailureError(message)
            raise BaiduImageInvalidError(message)
        if category == ErrorCategory.PERMISSION or category == ErrorCategory.TOKEN:
            raise BaiduPermissionError(message)
        if category == ErrorCategory.INVALID_PARAM:
            raise BaiduParamError(message)
        # RATE_LIMIT 和 SERVER 允许重试，不抛异常

    return category, message, handled
