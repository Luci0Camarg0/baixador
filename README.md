# Baixador

Baixador local de músicas, vídeos e fotos, sem anúncios. Você cola um link do **Spotify** (música, álbum, playlist), do **YouTube** (vídeo, playlist) ou do **Instagram** (reel, vídeo, foto, carrossel) — ou digita o nome da música — e ele salva em **MP3**, **M4A**, **MP4** ou **JPG**.

Roda no seu computador; nada passa por servidores de terceiros além do Spotify e do YouTube.

## Como funciona

- **Spotify:** lê nome, artista, duração e capa da página pública do link, procura a faixa equivalente no YouTube Music e escolhe pela duração. O áudio vem do YouTube, não do Spotify. O arquivo sai com título, artista, ano e capa.
- **YouTube:** baixa direto com o [yt-dlp](https://github.com/yt-dlp/yt-dlp) e converte com o ffmpeg.
- **Instagram:** reels e vídeos em MP4 (ou só o áudio em MP3/M4A); fotos sempre em JPG na resolução máxima; carrossel vira um item por foto/vídeo. Funciona sem login para posts públicos.
- Baixa 4 itens ao mesmo tempo. Se o YouTube recusar um download (erro 403), tenta de novo sozinho por outros caminhos.

## Instalação

Precisa de três programas:

| Programa | Windows | macOS | Linux (Debian/Ubuntu) |
|---|---|---|---|
| Python 3.10+ | `winget install Python.Python.3.13` | `brew install python` | `sudo apt install python3 python3-pip` |
| ffmpeg | `winget install Gyan.FFmpeg` | `brew install ffmpeg` | `sudo apt install ffmpeg` |
| Node.js | `winget install OpenJS.NodeJS.LTS` | `brew install node` | `sudo apt install nodejs` |

Depois baixe este repositório (botão **Code → Download ZIP**, ou `git clone https://github.com/Luci0Camarg0/baixador`) e extraia numa pasta.

## Uso

**Windows:** dois cliques em `iniciar.bat`.

**macOS / Linux:**

```bash
chmod +x iniciar.sh && ./iniciar.sh
```

Na primeira vez ele instala as dependências do Python sozinho. O navegador abre em `http://127.0.0.1:8765`. As músicas ficam na mesma pasta do programa.

### Pelo celular (ou outro aparelho no mesmo Wi‑Fi)

1. No computador, abra `iniciar-rede.bat` (ou `./iniciar.sh --lan`).
2. Se o Windows perguntar sobre o firewall, permita em **redes privadas**.
3. A janela mostra um endereço como `http://192.168.0.10:8765`. Abra esse endereço no navegador do celular.
4. Cole o link, toque em **Baixar** e, quando ficar pronto, toque em **Salvar** para levar o arquivo para o aparelho.

O computador precisa ficar ligado com a janela aberta: é ele que baixa e converte. No modo rede, qualquer aparelho conectado ao mesmo Wi‑Fi consegue usar o Baixador — use só em redes de confiança.

### Fora de casa

O GitHub só guarda o código; ele não executa o Baixador. Para usar longe de casa há dois caminhos:

**1. No notebook que você leva junto:** instale o Baixador nele (seção Instalação) e use normalmente, em qualquer internet.

**2. Pelo celular, usando o PC de casa:** com o [Tailscale](https://tailscale.com) (gratuito para uso pessoal), o celular enxerga o PC de casa de qualquer lugar, sem abrir portas no roteador.

1. Instale o Tailscale no PC de casa e no celular e entre com a mesma conta nos dois.
2. No PC, deixe o `iniciar-rede.bat` aberto.
3. No app do Tailscale, copie o endereço do PC (começa com `100.`).
4. No celular, com o Tailscale ligado, abra `http://100.x.x.x:8765`.

O PC de casa precisa estar ligado e sem suspender. Só aparelhos da sua conta Tailscale chegam até ele.

Hospedar o Baixador num servidor na nuvem não é recomendado: o YouTube bloqueia a maioria dos endereços de datacenter, e um baixador aberto na internet pode ser usado por qualquer pessoa.

## Limitações

- Playlists do Spotify trazem só as faixas que a página pública mostra (até 100); playlists privadas não funcionam.
- Em músicas com muitas versões (ao vivo, remix), a faixa escolhida no YouTube pode não ser a exata.
- A fonte do YouTube fica em torno de 128–160 kbps; escolher 320 kbps não melhora o som.
- Instagram sem login: vídeos até 720p e áudio de ~50 kbps (é o que o Instagram entrega). Stories e posts de contas privadas precisam de login.

### Instagram com login (opcional)

Se aparecer "O Instagram pediu login", é post privado, story ou o Instagram limitou o acesso anônimo. Para resolver:

1. No navegador onde você está logado no Instagram, instale uma extensão que exporte cookies no formato Netscape (ex.: "Get cookies.txt LOCALLY").
2. Abra instagram.com, exporte e salve o arquivo como `cookies.txt` na pasta do Baixador.
3. Reinicie o Baixador.

O `cookies.txt` é o seu login: não compartilhe e não envie para o GitHub (o `.gitignore` já impede). Use uma conta secundária se preferir.
- Se o YouTube mudar algo e os downloads pararem, atualize: `python -m pip install --upgrade -r requirements.txt`.

## Uso responsável

Use apenas para conteúdo que você tem direito de baixar (suas próprias músicas, obras livres ou com autorização). Respeite os termos de uso dos serviços e a lei de direitos autorais do seu país.
