import cv2
import numpy as np
from PIL import Image


def load_image(file, area=None):
    """
    Load an image like pillow and drop alpha channel.

    Args:
        file (str):
        area (tuple):

    Returns:
        np.ndarray:
    """
    # always remember to close Image object
    with Image.open(file) as f:
        if area is not None:
            f = f.crop(area)

        image = np.array(f)

    channel = image_channel(image)
    if channel == 4:
        image = cv2.cvtColor(image, cv2.COLOR_RGBA2RGB)

    return image


def save_image(image, file):
    """
    Save an image like pillow.

    Args:
        image (np.ndarray):
        file (str):
    """
    # image = cv2.cvtColor(image, cv2.COLOR_RGB2BGR)
    # cv2.imwrite(file, image)
    Image.fromarray(image).save(file)


def copy_image(src):
    """
    Equivalent to image.copy() but a little bit faster

    Time cost to copy a 1280*720*3 image:
        image.copy()      0.743ms
        copy_image(image) 0.639ms
    """
    # cv2.copyTo(src, None, dst) 3-arg form was removed in opencv 4.11
    return cv2.copyTo(src, None)


def crop(image, area, copy=True):
    """
    Crop image like pillow, when using opencv / numpy.
    Provides a black background if cropping outside of image.

    Args:
        image (np.ndarray):
        area:
        copy (bool):

    Returns:
        np.ndarray:
    """
    # map(round, area)
    x1, y1, x2, y2 = area
    x1 = round(x1)
    y1 = round(y1)
    x2 = round(x2)
    y2 = round(y2)
    # h, w = image.shape[:2]
    shape = image.shape
    h = shape[0]
    w = shape[1]
    # top, bottom, left, right
    # border = np.maximum((0 - y1, y2 - h, 0 - x1, x2 - w), 0)
    overflow = False
    if y1 >= 0:
        top = 0
        if y1 >= h:
            overflow = True
    else:
        top = -y1
    if y2 > h:
        bottom = y2 - h
    else:
        bottom = 0
        if y2 <= 0:
            overflow = True
    if x1 >= 0:
        left = 0
        if x1 >= w:
            overflow = True
    else:
        left = -x1
    if x2 > w:
        right = x2 - w
    else:
        right = 0
        if x2 <= 0:
            overflow = True
    # If overflowed, return empty image
    if overflow:
        if len(shape) == 2:
            size = (y2 - y1, x2 - x1)
        else:
            size = (y2 - y1, x2 - x1, shape[2])
        return np.zeros(size, dtype=image.dtype)
    # x1, y1, x2, y2 = np.maximum((x1, y1, x2, y2), 0)
    if x1 < 0:
        x1 = 0
    if y1 < 0:
        y1 = 0
    if x2 < 0:
        x2 = 0
    if y2 < 0:
        y2 = 0
    # crop image
    image = image[y1:y2, x1:x2]
    # if border
    if top or bottom or left or right:
        if len(shape) == 2:
            value = 0
        else:
            value = tuple(0 for _ in range(image.shape[2]))
        return cv2.copyMakeBorder(image, top, bottom, left, right, borderType=cv2.BORDER_CONSTANT, value=value)
    elif copy:
        return copy_image(image)
    else:
        return image


def resize(image, size):
    """
    Resize image like pillow image.resize(), but implement in opencv.
    Pillow uses PIL.Image.NEAREST by default.

    Args:
        image (np.ndarray):
        size: (x, y)

    Returns:
        np.ndarray:
    """
    return cv2.resize(image, size, interpolation=cv2.INTER_NEAREST)


def image_channel(image):
    """
    Args:
        image (np.ndarray):

    Returns:
        int: 0 for grayscale, 3 for RGB.
    """
    return image.shape[2] if len(image.shape) == 3 else 0


def image_size(image):
    """
    Args:
        image (np.ndarray):

    Returns:
        int, int: width, height
    """
    shape = image.shape
    return shape[1], shape[0]


def image_paste(image, background, origin):
    """
    Paste an image on background.
    This method does not return a value, but instead updates the array "background".

    Args:
        image:
        background:
        origin: Upper-left corner, (x, y)
    """
    x, y = origin
    w, h = image_size(image)
    background[y : y + h, x : x + w] = image


def rgb2gray(image):
    """
    gray = ( MAX(r, g, b) + MIN(r, g, b)) / 2

    Args:
        image (np.ndarray): Shape (height, width, channel)

    Returns:
        np.ndarray: Shape (height, width)
    """
    # r, g, b = cv2.split(image)
    # return cv2.add(
    #     cv2.multiply(cv2.max(cv2.max(r, g), b), 0.5),
    #     cv2.multiply(cv2.min(cv2.min(r, g), b), 0.5)
    # )
    r, g, b = cv2.split(image)
    maximum = cv2.max(r, g)
    cv2.min(r, g, dst=r)
    cv2.max(maximum, b, dst=maximum)
    cv2.min(r, b, dst=r)
    # minimum = r
    cv2.convertScaleAbs(maximum, alpha=0.5, dst=maximum)
    cv2.convertScaleAbs(r, alpha=0.5, dst=r)
    cv2.add(maximum, r, dst=maximum)
    return maximum


def rgb2hsv(image):
    """
    Convert RGB color space to HSV color space.
    HSV is Hue Saturation Value.

    Args:
        image (np.ndarray): Shape (height, width, channel)

    Returns:
        np.ndarray: Hue (0~360), Saturation (0~100), Value (0~100).
    """
    image = cv2.cvtColor(image, cv2.COLOR_RGB2HSV).astype(float)
    cv2.multiply(image, (360 / 180, 100 / 255, 100 / 255, 0), dst=image)
    return image


def rgb2yuv(image):
    """
    Convert RGB to YUV color space.

    Args:
        image (np.ndarray): Shape (height, width, channel)

    Returns:
        np.ndarray: Shape (height, width)
    """
    image = cv2.cvtColor(image, cv2.COLOR_RGB2YUV)
    return image


def rgb2luma(image):
    """
    Convert RGB to the Y channel (Luminance) in YUV color space.

    Args:
        image (np.ndarray): Shape (height, width, channel)

    Returns:
        np.ndarray: Shape (height, width)
    """
    image = cv2.cvtColor(image, cv2.COLOR_RGB2YUV)
    luma, _, _ = cv2.split(image)
    return luma


def _image_grayscale(image):
    """
    Convert an image to a 2D grayscale image, the luminance of RGB and RGBA.

    Args:
        image (np.ndarray):

    Returns:
        np.ndarray: shape (height, width)

    Raises:
        ImageNotSupported: if the image has an unsupported channel count
    """
    channel = image_channel(image)
    if channel == 3:
        # RGB
        return cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    elif channel == 4:
        # RGBA
        return cv2.cvtColor(image, cv2.COLOR_RGBA2GRAY)
    elif channel == 0:
        # grayscale
        return image
    else:
        raise ImageNotSupported(f"shape={image.shape}")


def _row_flags(flat, threshold, foreground):
    """
    Get the per row content flags of a 2D image view.

    Args:
        flat (np.ndarray): 2D view of the image, shape (height, width * channel)
        threshold (int):
        foreground (bool): True to test color > threshold, False for color < threshold

    Returns:
        np.ndarray: bool array of shape (height,)
    """
    if not foreground:
        return flat.min(axis=1) < threshold
    if threshold == 0 and flat.dtype == np.uint8 and flat.shape[1] % 8 == 0:
        # A 64 bit word is non zero exactly when one of its bytes is, which is
        # the same test as max > 0, but reducing 8 bytes per step vectorizes
        # better than reducing single bytes on a 1280 wide screenshot.
        return np.bitwise_or.reduce(flat.view(np.uint64), axis=1) != 0
    return flat.max(axis=1) > threshold


def _bbox_of_gray(gray, threshold, foreground, error_message):
    """
    Get the bounding box of the content pixels of a grayscale image.

    A row belongs to the bbox when any of its pixels is content, and the same
    for a column, so reducing the rows and the columns of the bbox is enough.
    The reduction is done on the grayscale image instead of a boolean mask,
    which saves a full size allocation on every call.

    Args:
        gray (np.ndarray): 2D grayscale image
        threshold (int):
        foreground (bool): True if the content is the pixels > threshold,
            False if the content is the pixels < threshold
        error_message (str): Message of the error raised without any content

    Returns:
        tuple[int, int, int, int]: area, (x1, y1, x2, y2)

    Raises:
        ImageNotSupported: if the image has no content pixel
    """
    height, width = gray.shape
    row_content = _row_flags(gray, threshold, foreground)
    # argmax() answers 0 on an all False array, so the row has to be checked
    y1 = int(row_content.argmax())
    if not row_content[y1]:
        raise ImageNotSupported(error_message)
    y2 = int(height - row_content[::-1].argmax())
    # every content pixel is inside the rows of the bbox, so the columns of
    # that band are enough and the column scan is shorter than the whole image
    band = gray[y1:y2]
    if foreground:
        col_content = band.max(axis=0) > threshold
    else:
        col_content = band.min(axis=0) < threshold
    x1 = int(col_content.argmax())
    x2 = int(width - col_content[::-1].argmax())
    return x1, y1, x2, y2


def get_bbox(image, threshold=0):
    """
    Get outbound box of the content in image
    A opencv implementation of the getbbox() in pillow

    Args:
        image (np.ndarray):
        threshold (int):
            color > threshold will be considered as content
            color <= threshold will be considered background

    Returns:
        tuple[int, int, int, int]: area

    Raises:
        ImageNotSupported: if failed to get bbox
    """
    gray = _image_grayscale(image)
    return _bbox_of_gray(gray, threshold, True, 'Cannot get bbox from a pure black image')


def get_bbox_reversed(image, threshold=255):
    """
    Get outbound box of the content in image
    A opencv implementation, the reversed version of get_bbox()

    Args:
        image (np.ndarray):
        threshold (int):
            color < threshold will be considered as content
            color >= threshold will be considered background

    Returns:
        tuple[int, int, int, int]: area

    Raises:
        ImageNotSupported: if failed to get bbox
    """
    gray = _image_grayscale(image)
    return _bbox_of_gray(gray, threshold, False, 'Cannot get bbox from an image without content')


def extract_letters(image, letter=(255, 255, 255), threshold=128):
    """Set letter color to black, set background color to white.

    result = sat_mul(sat_add(max_c(sat_sub(image - l)), max_c(sat_sub(l - image))), 255 / threshold)
    where l = (r, g, b), sat_sub/sat_add/sat_mul are uint8 saturating ops,
    max_c takes the per-pixel maximum across channels, and the scale step
    is skipped when threshold = 255.
    For l = (255, 255, 255): result = sat_mul(max_c(~image), 255 / threshold).

    Args:
        image: Shape (height, width, channel)
        letter (tuple): Letter RGB.
        threshold (int):

    Returns:
        np.ndarray: Shape (height, width)
    """
    if tuple(letter) == (255, 255, 255):
        # MAX of the inverted image == inverted MIN of the image
        r, g, b = cv2.split(image)
        cv2.min(r, g, dst=r)
        cv2.min(r, b, dst=r)
        cv2.bitwise_not(r, dst=r)
        if threshold != 255:
            cv2.convertScaleAbs(r, alpha=255.0 / threshold, dst=r)
        return r
    # r, g, b = cv2.split(cv2.subtract(image, (*letter,)))
    # positive = cv2.max(cv2.max(r, g), b)
    # r, g, b = cv2.split(cv2.subtract((*letter, 0), image))
    # negative = cv2.max(cv2.max(r, g), b)
    # return cv2.multiply(cv2.add(positive, negative), 255.0 / threshold)
    h, w = image.shape[:2]
    if h * w < 30000:
        # The 3-channel path is faster on tiny images where per-call
        # overhead dominates
        diff = cv2.subtract(image, (*letter,))
        r, g, b = cv2.split(diff)
        cv2.max(r, g, dst=r)
        cv2.max(r, b, dst=r)
        positive = r
        cv2.subtract((*letter,), image, dst=diff)
        r, g, b = cv2.split(diff)
        cv2.max(r, g, dst=r)
        cv2.max(r, b, dst=r)
        negative = r
        if threshold != 255:
            cv2.addWeighted(positive, 255.0 / threshold, negative, 255.0 / threshold, 0, dst=positive)
        else:
            cv2.add(positive, negative, dst=positive)
        return positive
    # Per-channel subtract with buffer reuse wins on larger images
    r, g, b = cv2.split(image)
    lr, lg, lb = letter
    positive = cv2.subtract(r, lr)
    cv2.subtract(lr, r, dst=r)
    negative = r
    diff = cv2.subtract(g, lg)
    cv2.max(positive, diff, dst=positive)
    cv2.subtract(lg, g, dst=diff)
    cv2.max(negative, diff, dst=negative)
    cv2.subtract(b, lb, dst=diff)
    cv2.max(positive, diff, dst=positive)
    cv2.subtract(lb, b, dst=diff)
    cv2.max(negative, diff, dst=negative)
    if threshold != 255:
        cv2.addWeighted(positive, 255.0 / threshold, negative, 255.0 / threshold, 0, dst=positive)
    else:
        cv2.add(positive, negative, dst=positive)
    return positive


def extract_white_letters(image, threshold=128):
    """Set letter color to black, set background color to white.
    This function will discourage color pixels (Non-gray pixels)

    result = sat_mul(max' - 0.5 * min', 255 / threshold)
    where max' = max_c(255 - image) and min' = min_c(255 - image) are the
    per-pixel max/min of the inverted image across channels, and the scale
    step is skipped when threshold = 255.

    Args:
        image: Shape (height, width, channel)
        threshold (int):

    Returns:
        np.ndarray: Shape (height, width)
    """
    # r, g, b = cv2.split(cv2.subtract((255, 255, 255, 0), image))
    # minimum = cv2.min(cv2.min(r, g), b)
    # maximum = cv2.max(cv2.max(r, g), b)
    # maximum = cv2.multiply(maximum, 0.5)
    # minimum = cv2.multiply(minimum, 0.5)
    # return cv2.multiply(cv2.add(maximum, cv2.subtract(maximum, minimum)), 255.0 / threshold)
    r, g, b = cv2.split(image)
    maximum = cv2.max(r, g)
    cv2.min(r, g, dst=r)
    cv2.max(maximum, b, dst=maximum)
    cv2.min(r, b, dst=r)
    # r = MIN(r, g, b), maximum = MAX(r, g, b) in the original domain
    cv2.bitwise_not(r, dst=r)
    cv2.bitwise_not(maximum, dst=maximum)

    cv2.convertScaleAbs(r, alpha=0.5, dst=r)
    cv2.convertScaleAbs(maximum, alpha=0.5, dst=maximum)
    cv2.subtract(r, maximum, dst=maximum)
    if threshold != 255:
        cv2.addWeighted(r, 255.0 / threshold, maximum, 255.0 / threshold, 0, dst=r)
    else:
        cv2.add(r, maximum, dst=r)
    return r


def color_mapping(image, max_multiply=2):
    """
    Mapping color to 0-255.
    Minimum color to 0, maximum color to 255, multiply colors by 2 at max.

    Args:
        image (np.ndarray):
        max_multiply (int, float):

    Returns:
        np.ndarray:
    """
    image = image.astype(float)
    low, high = np.min(image), np.max(image)
    multiply = min(255 / (high - low), max_multiply)
    add = (255 - multiply * (low + high)) / 2
    # image = cv2.add(cv2.multiply(image, multiply), add)
    cv2.multiply(image, multiply, dst=image)
    cv2.add(image, add, dst=image)
    image[image > 255] = 255
    image[image < 0] = 0
    return image.astype(np.uint8)


def image_left_strip(image, threshold, length):
    """
    In `DAILY:200/200` strip `DAILY:` and leave `200/200`

    Args:
        image (np.ndarray): (height, width)
        threshold (int):
            0-255
            The first column with brightness lower than this
            will be considered as left edge.
        length (int):
            Strip this length of image after the left edge

    Returns:
        np.ndarray:
    """
    brightness = np.mean(image, axis=0)
    match = np.where(brightness < threshold)[0]

    if len(match):
        left = match[0] + length
        total = image.shape[1]
        if left < total:
            image = image[:, left:]
    return image


def red_overlay_transparency(color1, color2, red=247):
    """Calculate the transparency of red overlay.

    Args:
        color1: origin color.
        color2: changed color.
        red(int): red color 0-255. Default to 247.

    Returns:
        float: 0-1
    """
    return (color2[0] - color1[0]) / (red - color1[0])


class ImageNotSupported(Exception):
    """
    Raised if we can't perform image calculation on this image
    """

    pass
