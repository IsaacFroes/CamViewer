"""Interface translations. English text is the key; add a language by adding a dictionary."""
from PySide6.QtCore import QLocale

LANGUAGES = {"en": "English", "pt": "Português (Brasil)"}

_lang = "en"


def system_language() -> str:
    return "pt" if QLocale.system().language() == QLocale.Portuguese else "en"


def set_language(code: str):
    global _lang
    _lang = code if code in LANGUAGES else "en"


def language() -> str:
    return _lang


def tr(text: str, **kw) -> str:
    if _lang == "pt":
        text = PT.get(text, text)
    return text.format(**kw) if kw else text


PT = {
    # ---- main window
    "Add camera": "Adicionar câmera",
    "Scan network": "Procurar na rede",
    "Add a camera by IP address (Ctrl+N)": "Adicionar uma câmera pelo endereço IP (Ctrl+N)",
    "Find cameras on your network automatically (Ctrl+F)": "Encontrar câmeras na sua rede automaticamente (Ctrl+F)",
    "CAMERAS": "CÂMERAS",
    "Click to select, double-click to view.\nDrag to reorder. Right-click for options.":
        "Clique para selecionar, clique duas vezes para ver.\nArraste para reordenar. Botão direito para opções.",
    "No cameras yet.": "Nenhuma câmera ainda.",
    "Snapshots": "Capturas",
    "Open the snapshots folder": "Abrir a pasta de capturas",
    "Language": "Idioma",
    "Back to all cameras (Esc)": "Voltar para todas as câmeras (Esc)",
    "All cameras": "Todas as câmeras",
    "Welcome": "Bem-vindo",
    "Previous page (PgUp)": "Página anterior (PgUp)",
    "Next page (PgDn)": "Próxima página (PgDn)",
    "Page {page} of {pages}": "Página {page} de {pages}",
    "Fit all cameras (Ctrl+0)": "Mostrar todas as câmeras (Ctrl+0)",
    "One camera per page (Ctrl+1)": "Uma câmera por página (Ctrl+1)",
    "4 cameras per page (Ctrl+2)": "4 câmeras por página (Ctrl+2)",
    "9 cameras per page (Ctrl+3)": "9 câmeras por página (Ctrl+3)",
    "16 cameras per page (Ctrl+4)": "16 câmeras por página (Ctrl+4)",
    "Full screen (F11)": "Tela cheia (F11)",
    "Exit full screen (Esc)": "Sair da tela cheia (Esc)",
    "No cameras yet": "Nenhuma câmera ainda",
    "Scan your network to find cameras automatically,\nor add one by its IP address.":
        "Procure na sua rede para encontrar câmeras automaticamente,\nou adicione uma pelo endereço IP.",
    "Add by IP address": "Adicionar pelo IP",
    "{live} of {total} live": "{live} de {total} ao vivo",
    "Live": "Ao vivo",
    "Connecting": "Conectando",
    "Offline": "Offline",
    "Not checked": "Não verificada",
    "Ready": "Pronto",
    "Added {name}": "{name} adicionada",
    "Saved {name}": "{name} salva",
    "Remove camera": "Remover câmera",
    "Remove “{name}” ({ip}) from your list?": "Remover “{name}” ({ip}) da sua lista?",
    "The camera itself is not changed.": "A câmera em si não é alterada.",
    "Remove": "Remover",
    "Cancel": "Cancelar",
    "Removed {name}": "{name} removida",
    "Select a camera first, then take a snapshot.": "Selecione uma câmera primeiro e depois capture a imagem.",
    "Saving snapshot…": "Salvando captura…",
    "Snapshot saved: {path}": "Captura salva: {path}",
    "Can't take a snapshot: {name} has no live video.": "Não foi possível capturar: {name} está sem vídeo ao vivo.",
    "View this camera": "Ver esta câmera",
    "Back to all cameras": "Voltar para todas as câmeras",
    "Take snapshot": "Capturar imagem",
    "Reconnect": "Reconectar",
    "Edit…": "Editar…",
    "Open camera web page": "Abrir página web da câmera",
    "Copy stream URL": "Copiar URL do vídeo",
    "Stream URL copied. It includes the password.": "URL do vídeo copiada. Ela inclui a senha.",
    # ---- video tiles
    "Turn sound on": "Ligar o som",
    "Turn sound off": "Desligar o som",
    "Show only this camera": "Mostrar só esta câmera",
    "Connecting…": "Conectando…",
    "Stream stopped. Reconnecting…": "O vídeo parou. Reconectando…",
    "No signal from {ip}": "Sem sinal de {ip}",
    "No signal": "Sem sinal",
    "Move camera": "Mover câmera",
    "Show the correction on the picture": "Ver correção na imagem",
    "While a saved position is being lined up with its picture, draw the picture's outline and the remaining error over the video.": "Enquanto uma posição salva é acertada pela foto, mostra o contorno da foto e o erro que falta por cima do vídeo.",
    "“{name}” lined up": "“{name}” no lugar",
    "“{name}”: view not recognised": "“{name}”: imagem não reconhecida",
    "“{name}”: nearly there": "“{name}”: quase lá",
    "“{name}”: video froze": "“{name}”: o vídeo travou",
    "“{name}”: no picture": "“{name}”: sem imagem",
    "Correction stopped": "Correção interrompida",
    "going to the position…": "indo para a posição…",
    "comparing with the picture…": "comparando com a foto…",
    "nudging the camera…": "ajustando a câmera…",
    "waiting for the video to catch up…": "esperando o vídeo atualizar…",
    "Lining up “{name}”": "Acertando “{name}”",
    "step {n}": "passo {n}",
    "off by {p}%": "erro de {p}%",
    "Found {name} at its new address {ip}.": "{name} foi encontrada no novo endereço {ip}.",
    "Swap left and right": "Trocar esquerda e direita",
    "Turn this on if the camera moves the opposite way to the arrows.": "Ligue se a câmera se mover para o lado contrário das setas.",
    "Light picture: quicker on a weak connection. Click for the sharp picture.": "Imagem leve: mais rápida em conexão fraca. Clique para a imagem nítida.",
    "Sharp picture. Click for the light picture if it lags or freezes.": "Imagem nítida. Clique para a imagem leve se atrasar ou travar.",
    "Catching up with the live picture…": "Alcançando a imagem ao vivo…",
    "Weak connection: {name} now uses the light picture (click SD for the sharp picture again).": "Conexão fraca: {name} agora usa a imagem leve (clique em SD para voltar ao HD).",
    "{name}: light picture, quicker on a weak connection.": "{name}: imagem leve, mais rápida em conexão fraca.",
    "{name}: sharp picture.": "{name}: imagem nítida.",
    "Up": "Para cima",
    "Left": "Para a esquerda",
    "Right": "Para a direita",
    "Down": "Para baixo",
    "Zoom out": "Afastar",
    "Zoom in": "Aproximar",
    "Speed": "VELOCIDADE",
    "Slow": "Lenta",
    "Normal": "Normal",
    "Fast": "Rápida",
    "Saved positions": "POSIÇÕES SALVAS",
    "Click to move the camera there. Right-click to update or delete.":
        "Clique para mover a câmera até lá. Clique com o botão direito para atualizar ou apagar.",
    "Update to where the camera points now": "Atualizar para onde a câmera aponta agora",
    "No picture yet: point the camera exactly, then right-click > Update, so the app can correct the position by itself.":
        "Ainda sem foto: aponte a câmera direitinho e use botão direito > Atualizar, para o app corrigir a posição sozinho.",
    "Lining up “{name}” with its picture…": "Acertando “{name}” pela foto…",
    "“{name}”: lined up with its picture.": "“{name}”: posição corrigida pela foto.",
    "“{name}”: already in place.": "“{name}”: já está no lugar.",
    "“{name}”: couldn't recognise the view. Point the camera by hand and use Update.":
        "“{name}”: não reconheci a imagem. Aponte a câmera manualmente e use Atualizar.",
    "“{name}”: nearly there; couldn't line it up exactly.": "“{name}”: quase lá; não consegui acertar exatamente.",
    "“{name}”: no live picture to check the position.": "“{name}”: sem imagem ao vivo para conferir a posição.",
    "“{name}”: the video froze, so the position couldn't be checked.":
        "“{name}”: o vídeo travou, então não deu para conferir a posição.",
    "“{name}” now points here.": "“{name}” agora aponta para cá.",
    "None yet. Point the camera, then save the position.": "Nenhuma ainda. Aponte a câmera e salve a posição.",
    "Save this position": "Salvar esta posição",
    "Tip: the arrow keys move the camera too.": "Dica: as setas do teclado também movem a câmera.",
    "Checking the camera's controls…": "Verificando os controles da câmera…",
    "Name for this position:": "Nome desta posição:",
    "Position {n}": "Posição {n}",
    "Delete position": "Apagar posição",
    "Hold an arrow to move the camera.": "Segure uma seta para mover a câmera.",
    "The camera didn't respond: {reason}": "A câmera não respondeu: {reason}",
    "Connected, but the camera sends no video": "Conectada, mas a câmera não envia imagem",
    "Check the camera's video settings (H.264 works best), or close other apps watching it.": "Verifique as configurações de vídeo da câmera (H.264 funciona melhor) ou feche outros apps que a estejam usando.",
    "XMEye / iCSee / generic": "XMEye / iCSee / genérica",
    "Last seen at {time}": "Visto pela última vez às {time}",
    "Retrying in {s}s…": "Tentando de novo em {s}s…",
    "Retrying…": "Tentando de novo…",
    # ---- add / edit dialog
    "Edit camera": "Editar câmera",
    "Add a camera": "Adicionar uma câmera",
    "Enter the camera's IP address and login. Not sure about the brand? Click Auto-detect.":
        "Digite o endereço IP e o login da câmera. Não sabe a marca? Clique em Detectar.",
    "Name": "Nome",
    "e.g. Front door": "ex.: Portão da frente",
    "IP address": "Endereço IP",
    "e.g. 192.168.1.100": "ex.: 192.168.1.100",
    "RTSP port, usually 554": "Porta RTSP, normalmente 554",
    "Port": "Porta",
    "Username": "Usuário",
    "Password": "Senha",
    "Camera password": "Senha da câmera",
    "Show password": "Mostrar senha",
    "Auto-detect": "Detectar",
    "Try every known brand and pick the one that works": "Testa todas as marcas conhecidas e escolhe a que funciona",
    "Brand": "Marca",
    "Advanced: stream paths": "Avançado: caminhos do vídeo",
    "Main stream": "Vídeo principal",
    "Sub stream": "Vídeo secundário",
    "Optional, lower quality stream for the grid": "Opcional, vídeo de menor qualidade para a grade",
    "A path like /stream1, or a full rtsp:// URL. {user}, {password} and {ip} are filled in for you.":
        "Um caminho como /stream1, ou uma URL rtsp:// completa. {user}, {password} e {ip} são preenchidos automaticamente.",
    "Test connection": "Testar conexão",
    "Save camera": "Salvar câmera",
    "Brand unknown. Enter the login and click Auto-detect.": "Marca desconhecida. Digite o login e clique em Detectar.",
    "Stream URL: ": "URL do vídeo: ",
    "Enter the camera's IP address.": "Digite o endereço IP da câmera.",
    "That doesn't look like an IP address (example: 192.168.1.100).":
        "Isso não parece um endereço IP (exemplo: 192.168.1.100).",
    "Testing connection…": "Testando conexão…",
    "Trying known camera brands…": "Testando marcas conhecidas…",
    "Found it: {brand}{codec}. Click {button} to save.": "Encontrada: {brand}{codec}. Clique em {button} para salvar.",
    "The camera is there, but rejected the username or password.":
        "A câmera respondeu, mas recusou o usuário ou a senha.",
    "Couldn't detect the brand. Choose “Custom path / URL” and enter the RTSP path from the camera's manual.":
        "Não foi possível detectar a marca. Escolha “Caminho / URL personalizado” e digite o caminho RTSP do manual da câmera.",
    "Enter the main stream path or URL.": "Digite o caminho ou a URL do vídeo principal.",
    "Custom path / URL": "Caminho / URL personalizado",
    # ---- connection test results
    "Connected. {codec}video stream found.": "Conectado. Vídeo {codec}encontrado.",
    "The camera rejected the username or password.": "A câmera recusou o usuário ou a senha.",
    "Camera found, but there is no stream at this path. Try Auto-detect or another brand.":
        "Câmera encontrada, mas não há vídeo neste caminho. Tente Detectar ou outra marca.",
    "Can't reach {host}:{port}. Check the IP address and that the camera is powered on.":
        "Não foi possível acessar {host}:{port}. Verifique o endereço IP e se a câmera está ligada.",
    "Unexpected reply from the camera ({detail}).": "Resposta inesperada da câmera ({detail}).",
    # ---- scan dialog
    "Find cameras on your network": "Encontre câmeras na sua rede",
    "Starting…": "Iniciando…",
    "Name / model": "Nome / modelo",
    "Ports": "Portas",
    "Scan again": "Procurar de novo",
    "Add by IP instead…": "Adicionar pelo IP…",
    "Close": "Fechar",
    "Scan failed: {error}": "Falha na busca: {error}",
    "Found 1 camera. Click Add (or double-click the row) to add it.":
        "1 câmera encontrada. Clique em Adicionar (ou clique duas vezes na linha) para adicioná-la.",
    "Found {n} cameras. Click Add (or double-click a row) to add one.":
        "{n} câmeras encontradas. Clique em Adicionar (ou clique duas vezes numa linha) para adicionar.",
    "Scan finished.": "Busca concluída.",
    "No cameras found. Make sure the camera is powered on and connected to the same network as this computer, or add it by IP address.":
        "Nenhuma câmera encontrada. Verifique se a câmera está ligada e na mesma rede deste computador, ou adicione pelo endereço IP.",
    "Unknown": "Desconhecida",
    "✓ Added": "✓ Adicionada",
    "Add": "Adicionar",
    "Already added": "Já adicionada",
    "{ip} is already in your camera list.": "{ip} já está na sua lista de câmeras.",
    "Also answers at {ips}": "Também responde em {ips}",
    "This is the same camera, answering on more than one IP address.":
        "É a mesma câmera, respondendo em mais de um endereço IP.",
    # ---- discovery progress
    "No network connection found.": "Nenhuma conexão de rede encontrada.",
    "Asking cameras to identify themselves…": "Pedindo para as câmeras se identificarem…",
    "Checking {n} addresses on {nets}…": "Verificando {n} endereços em {nets}…",
    "Identifying cameras…": "Identificando câmeras…",
    # ---- start-up
    "The video engine could not be loaded.": "Não foi possível carregar o mecanismo de vídeo.",
    # ---- cloud relay
    "Cloud relay": "Relay na nuvem",
    "Cloud relay: {address}": "Relay na nuvem: {address}",
    "Watch your cameras away from home through your own server":
        "Veja suas câmeras fora de casa pelo seu próprio servidor",
    "Watch your cameras away from home through your own server. The app uses it only when a camera can't be reached directly.":
        "Veja suas câmeras fora de casa pelo seu próprio servidor. O app só usa o relay quando não alcança a câmera diretamente.",
    "Relay address": "Endereço do relay",
    "Key": "Chave",
    "Show key": "Mostrar chave",
    "Test": "Testar",
    "Save": "Salvar",
    "Turn off": "Desligar",
    "Enter the relay's address and key.": "Informe o endereço e a chave do relay.",
    "Checking the relay…": "Verificando o relay…",
    "The relay answers, but has no cameras yet.": "O relay responde, mas ainda não tem câmeras.",
    "The relay answers. Cameras on it: {names}": "O relay responde. Câmeras nele: {names}",
    "The relay refused the key.": "O relay recusou a chave.",
    "Couldn't reach the relay: {reason}": "Não foi possível acessar o relay: {reason}",
    "Through the cloud relay": "Pelo relay na nuvem",
    # ---- backup of saved positions
    "Backup":
        "Backup",
    "Keep the names and pictures of the saved positions in a file, or bring them from one.":
        "Guarde os nomes e as fotos das posições salvas em um arquivo, ou traga de um.",
    "Camera is pointing near it: line up and save":
        "A câmera já está perto: acertar e salvar",
    "Forget this position":
        "Esquecer esta posição",
    "Export positions to a file…":
        "Exportar posições para um arquivo…",
    "Import positions from a file…":
        "Importar posições de um arquivo…",
    "(lost)":
        "(perdida)",
    "The camera lost this position. Point the camera near what the picture shows, then click here to line it up and save it again.":
        "A câmera perdeu esta posição. Aponte a câmera para perto do que a foto mostra e clique aqui para acertar e salvar de novo.",
    "The camera lost this position and there is no picture of it. Point the camera there and save it again with the same name.":
        "A câmera perdeu esta posição e não há foto dela. Aponte a câmera para lá e salve de novo com o mesmo nome.",
    "The camera lost {n} saved position(s). Point it near one, then click it in the list to save it again.":
        "A câmera perdeu {n} posição(ões). Aponte para perto de uma e clique nela na lista para salvar de novo.",
    "“{name}”: lined up and saved in the camera again.":
        "“{name}”: acertada pela foto e salva de novo na câmera.",
    "“{name}”: not saved, the view doesn't match its picture. Point the camera closer and try again.":
        "“{name}”: não foi salva, a imagem não bate com a foto. Aponte a câmera mais perto e tente de novo.",
    "{n} position(s) saved to the file.":
        "{n} posição(ões) salva(s) no arquivo.",
    "{n} position(s) brought from the file.":
        "{n} posição(ões) trazida(s) do arquivo.",
    "This file isn't a CamViewer positions backup.":
        "Este arquivo não é um backup de posições do CamViewer.",
    "Couldn't write or read the positions backup: {reason}":
        "Não foi possível gravar ou ler o backup das posições: {reason}",
}
