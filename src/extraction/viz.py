import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle
from PIL import Image
from schemas import Product


def denormalize_bbox(bbox, img_width, img_height):
    """Gemini bboxes are [ymin, xmin, ymax, xmax] on a 0-1000 scale."""
    ymin, xmin, ymax, xmax = bbox 
    return (
        xmin / 1000 * img_width,
        ymin / 1000 * img_height,
        xmax / 1000 * img_width,
        ymax / 1000 * img_height,
    )


def draw_product_cells(img, products):
    _fig, ax = plt.subplots(figsize=(12, 12))
    ax.imshow(img)

    for product in products:
        if not product.is_product_photo or not product.bounding_box:
            continue
        x0, y0, x1, y1 = denormalize_bbox(product.bounding_box, img.width, img.height)
        rect = Rectangle((x0, y0), x1 - x0, y1 - y0, edgecolor='red', facecolor='none', linewidth=2)
        ax.add_patch(rect)
        label = f"{product.product_name} ({product.price})"
        ax.text(x0, y0, label, color='white', fontsize=8, bbox={'facecolor': 'red', 'alpha': 0.7, 'pad': 1})

    ax.axis('off')
    plt.show()


def crop_product(img: Image.Image, product: Product):
    if not product.bounding_box:
        raise ValueError("Product does not have a bounding box.")
    
    x0, y0, x1, y1 = denormalize_bbox(product.bounding_box, img.width, img.height)
    return img.crop((x0, y0, x1, y1))