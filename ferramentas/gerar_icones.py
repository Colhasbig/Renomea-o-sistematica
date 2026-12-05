"""
gerar_icones.py - Prepara as imagens do programa a partir das logos.

  assets/marca_fic.jpg     logo da FIC (vai no cabeçalho do programa)
  assets/icone_app.png     logo do aplicativo (opcional). Se existir, vira o ícone
                           da janela e do .exe; senão, o ícone usa a logo da FIC.

Gera: assets/logo_cabecalho(_2x).png, assets/icone.png, assets/icone.ico e os
      desenhos das caixas de seleção (check_*.png, radio_*.png), em 1x e 2x
Rodar:  python ferramentas/gerar_icones.py     (precisa do Pillow: pip install pillow)
"""
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

ASSETS = Path(__file__).resolve().parents[1] / "assets"


def sem_fundo(caminho: Path) -> Image.Image:
    """Tira o fundo branco/claro que encosta nas bordas e corta as sobras."""
    original = Image.open(caminho)
    if "A" in original.getbands():
        # Já tem transparência (às vezes parcial até dentro do desenho): põe sobre
        # branco, que é o fundo em que a logo foi pensada, e recorta de novo abaixo.
        branco = Image.new("RGBA", original.size, (255, 255, 255, 255))
        img = Image.alpha_composite(branco, original.convert("RGBA")).convert("RGB")
    else:
        img = original.convert("RGB")
    marcador = (255, 0, 255)
    copia = img.copy()
    for canto in [(0, 0), (img.width - 1, 0), (0, img.height - 1), (img.width - 1, img.height - 1)]:
        if sum(copia.getpixel(canto)) > 690:  # canto claro = fundo
            ImageDraw.floodfill(copia, canto, marcador, thresh=40)
    # Transparente onde ficou o marcador (fundo), opaco no resto
    diferenca = ImageChops.difference(copia, Image.new("RGB", img.size, marcador)).convert("L")
    rgba = img.convert("RGBA")
    rgba.putalpha(diferenca.point(lambda v: 255 if v > 0 else 0))
    rgba = rgba.crop(rgba.getbbox())
    lado = max(rgba.size)
    quadrado = Image.new("RGBA", (lado, lado), (0, 0, 0, 0))
    quadrado.paste(rgba, ((lado - rgba.width) // 2, (lado - rgba.height) // 2))
    return quadrado


VERMELHO, BORDA, BRANCO = (229, 51, 59, 255), (176, 182, 191, 255), (255, 255, 255, 255)


def indicadores(lado: int, sufixo: str):
    """Desenha caixa de seleção e botão de opção (com 4x de resolução, depois reduz)."""
    g = lado * 4
    def salvar(img, nome):
        pequeno = img.resize((lado, lado), Image.LANCZOS)
        com_margem = Image.new("RGBA", (lado + lado // 2, lado))  # espaço até o texto
        com_margem.paste(pequeno, (0, 0))
        com_margem.save(ASSETS / f"{nome}{sufixo}.png")
    w = max(4, g // 12)   # espessura da borda

    img = Image.new("RGBA", (g, g)); d = ImageDraw.Draw(img)
    d.rounded_rectangle([w, w, g - w, g - w], radius=g // 5, fill=BRANCO, outline=BORDA, width=w)
    salvar(img, "check_off")
    img = Image.new("RGBA", (g, g)); d = ImageDraw.Draw(img)
    d.rounded_rectangle([w, w, g - w, g - w], radius=g // 5, fill=VERMELHO)
    d.line([(g * .27, g * .52), (g * .44, g * .68), (g * .74, g * .34)], fill=BRANCO,
           width=int(g * .11), joint="curve")
    salvar(img, "check_on")
    img = Image.new("RGBA", (g, g)); d = ImageDraw.Draw(img)
    d.ellipse([w, w, g - w, g - w], fill=BRANCO, outline=BORDA, width=w)
    salvar(img, "radio_off")
    img = Image.new("RGBA", (g, g)); d = ImageDraw.Draw(img)
    d.ellipse([w, w, g - w, g - w], fill=BRANCO, outline=VERMELHO, width=int(w * 1.6))
    d.ellipse([g * .3, g * .3, g * .7, g * .7], fill=VERMELHO)
    salvar(img, "radio_on")


def main():
    marca = sem_fundo(ASSETS / "marca_fic.jpg")
    marca.resize((44, 44), Image.LANCZOS).save(ASSETS / "logo_cabecalho.png")
    marca.resize((88, 88), Image.LANCZOS).save(ASSETS / "logo_cabecalho_2x.png")
    indicadores(16, "")
    indicadores(32, "_2x")

    origem_icone = ASSETS / "icone_app.png"
    icone = sem_fundo(origem_icone) if origem_icone.exists() else marca
    icone.resize((256, 256), Image.LANCZOS).save(ASSETS / "icone.png")
    icone.save(ASSETS / "icone.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("Imagens geradas em", ASSETS)


if __name__ == "__main__":
    main()
