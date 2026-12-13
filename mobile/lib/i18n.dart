/// Interface translations. English text is the key (same scheme as the Windows app).
library;

import 'dart:ui' show PlatformDispatcher;

const languages = {'en': 'English', 'pt': 'Português (Brasil)'};

String language = 'en';

String systemLanguage() => PlatformDispatcher.instance.locale.languageCode == 'pt' ? 'pt' : 'en';

void setLanguage(String code) => language = languages.containsKey(code) ? code : 'en';

String tr(String text, [Map<String, Object?> kw = const {}]) {
  if (language == 'pt') text = _pt[text] ?? text;
  for (final e in kw.entries) {
    text = text.replaceAll('{${e.key}}', '${e.value}');
  }
  return text;
}

const _pt = {
  // ---- wall
  'Add camera': 'Adicionar câmera',
  'Scan network': 'Procurar na rede',
  'Language': 'Idioma',
  'No cameras yet': 'Nenhuma câmera ainda',
  'Scan your Wi-Fi to find cameras automatically, or add one by its IP address.':
      'Procure no seu Wi-Fi para encontrar câmeras automaticamente, ou adicione uma pelo endereço IP.',
  'Add by IP address': 'Adicionar pelo IP',
  '{live} of {total} live': '{live} de {total} ao vivo',
  'Live': 'Ao vivo',
  'Connecting': 'Conectando',
  'Offline': 'Offline',
  'Not checked': 'Não verificada',
  'Added {name}': '{name} adicionada',
  'Saved {name}': '{name} salva',
  'Remove camera': 'Remover câmera',
  'Remove “{name}” ({ip}) from your list?': 'Remover “{name}” ({ip}) da sua lista?',
  'The camera itself is not changed.': 'A câmera em si não é alterada.',
  'Remove': 'Remover',
  'Cancel': 'Cancelar',
  'Save': 'Salvar',
  'Retry': 'Tentar de novo',
  'Removed {name}': '{name} removida',
  "Can't take a snapshot: {name} has no live video.": 'Não foi possível capturar: {name} está sem vídeo ao vivo.',
  'Snapshot saved to Pictures/CamViewer.': 'Captura salva em Imagens/CamViewer.',
  "Couldn't save the snapshot: {error}": 'Não foi possível salvar a captura: {error}',
  'View this camera': 'Ver esta câmera',
  'Take snapshot': 'Capturar imagem',
  'Reconnect': 'Reconectar',
  'Edit…': 'Editar…',
  'Move earlier': 'Mover para antes',
  'Move later': 'Mover para depois',
  'Full screen': 'Tela cheia',
  // ---- video
  'Connecting…': 'Conectando…',
  'Stream stopped. Reconnecting…': 'O vídeo parou. Reconectando…',
  'No signal from {ip}': 'Sem sinal de {ip}',
  'No signal': 'Sem sinal',
  'Last seen at {time}': 'Visto pela última vez às {time}',
  'Found {name} at its new address {ip}.': '{name} foi encontrada no novo endereço {ip}.',
  'Light picture: quicker on a weak connection. Tap for the sharp picture.':
      'Imagem leve: mais rápida em conexão fraca. Toque para a imagem nítida.',
  'Sharp picture. Tap for the light picture if it lags or freezes.':
      'Imagem nítida. Toque para a imagem leve se atrasar ou travar.',
  '{name}: light picture, quicker on a weak connection.': '{name}: imagem leve, mais rápida em conexão fraca.',
  '{name}: sharp picture.': '{name}: imagem nítida.',
  // ---- PTZ
  'Move camera': 'Mover câmera',
  'Up': 'Para cima',
  'Left': 'Para a esquerda',
  'Right': 'Para a direita',
  'Down': 'Para baixo',
  'Zoom out': 'Afastar',
  'Zoom in': 'Aproximar',
  'Speed': 'Velocidade',
  'Slow': 'Lenta',
  'Normal': 'Normal',
  'Fast': 'Rápida',
  'Swap left and right': 'Trocar esquerda e direita',
  'Turn this on if the camera moves the opposite way to the arrows.':
      'Ligue se a câmera se mover para o lado contrário das setas.',
  'Saved positions': 'Posições salvas',
  'Tap to move the camera there. Hold to update or delete.':
      'Toque para mover a câmera até lá. Segure para atualizar ou apagar.',
  'Update to where the camera points now': 'Atualizar para onde a câmera aponta agora',
  '“{name}” now points here.': '“{name}” agora aponta para cá.',
  'Saved “{name}”.': '“{name}” salva.',
  'Going to “{name}”…': 'Indo para “{name}”…',
  'None yet. Point the camera, then save the position.': 'Nenhuma ainda. Aponte a câmera e salve a posição.',
  'Save this position': 'Salvar esta posição',
  "Checking the camera's controls…": 'Verificando os controles da câmera…',
  'Name for this position:': 'Nome desta posição:',
  'Position {n}': 'Posição {n}',
  'Delete position': 'Apagar posição',
  "The camera didn't respond: {reason}": 'A câmera não respondeu: {reason}',
  // ---- add / edit
  'Edit camera': 'Editar câmera',
  'Add a camera': 'Adicionar uma câmera',
  "Enter the camera's IP address and login. Not sure about the brand? Tap Auto-detect.":
      'Digite o endereço IP e o login da câmera. Não sabe a marca? Toque em Detectar.',
  'Name': 'Nome',
  'e.g. Front door': 'ex.: Portão da frente',
  'IP address': 'Endereço IP',
  'e.g. 192.168.1.100': 'ex.: 192.168.1.100',
  'Port': 'Porta',
  'Username': 'Usuário',
  'Password': 'Senha',
  'Show password': 'Mostrar senha',
  'Auto-detect': 'Detectar',
  'Brand': 'Marca',
  'Main stream': 'Vídeo principal',
  'Sub stream': 'Vídeo secundário',
  'Optional, lower quality stream for the grid': 'Opcional, vídeo de menor qualidade para a grade',
  'A path like /stream1, or a full rtsp:// URL. {user}, {password} and {ip} are filled in for you.':
      'Um caminho como /stream1, ou uma URL rtsp:// completa. {user}, {password} e {ip} são preenchidos automaticamente.',
  'Test connection': 'Testar conexão',
  'Save camera': 'Salvar câmera',
  "Enter the camera's IP address.": 'Digite o endereço IP da câmera.',
  "That doesn't look like an IP address (example: 192.168.1.100).":
      'Isso não parece um endereço IP (exemplo: 192.168.1.100).',
  'Testing connection…': 'Testando conexão…',
  'Trying known camera brands…': 'Testando marcas conhecidas…',
  'Found it: {brand}{codec}. Tap {button} to save.': 'Encontrada: {brand}{codec}. Toque em {button} para salvar.',
  'The camera is there, but rejected the username or password.':
      'A câmera respondeu, mas recusou o usuário ou a senha.',
  "Couldn't detect the brand. Choose “Custom path / URL” and enter the RTSP path from the camera's manual.":
      'Não foi possível detectar a marca. Escolha “Caminho / URL personalizado” e digite o caminho RTSP do manual da câmera.',
  'Enter the main stream path or URL.': 'Digite o caminho ou a URL do vídeo principal.',
  'Custom path / URL': 'Caminho / URL personalizado',
  'XMEye / iCSee / generic': 'XMEye / iCSee / genérica',
  'Generic (/live/ch0)': 'Genérica (/live/ch0)',
  '{ip} is already in your camera list.': '{ip} já está na sua lista de câmeras.',
  'Camera {n}': 'Câmera {n}',
  // ---- connection test results
  'Connected. Video stream found.': 'Conectado. Vídeo encontrado.',
  'Connected. {codec} video stream found.': 'Conectado. Vídeo {codec} encontrado.',
  'The camera rejected the username or password.': 'A câmera recusou o usuário ou a senha.',
  'Camera found, but there is no stream at this path. Try Auto-detect or another brand.':
      'Câmera encontrada, mas não há vídeo neste caminho. Tente Detectar ou outra marca.',
  "Can't reach {host}:{port}. Check the IP address and that the camera is powered on.":
      'Não foi possível acessar {host}:{port}. Verifique o endereço IP e se a câmera está ligada.',
  'Unexpected reply from the camera ({detail}).': 'Resposta inesperada da câmera ({detail}).',
  // ---- scan
  'Starting…': 'Iniciando…',
  'Ports': 'Portas',
  'Scan again': 'Procurar de novo',
  'Add by IP instead…': 'Adicionar pelo IP…',
  'Scan failed: {error}': 'Falha na busca: {error}',
  'Found 1 camera. Tap it to add it.': '1 câmera encontrada. Toque nela para adicionar.',
  'Found {n} cameras. Tap one to add it.': '{n} câmeras encontradas. Toque numa para adicionar.',
  'No cameras found. Make sure the camera is powered on and on the same Wi-Fi as this phone, or add it by IP address.':
      'Nenhuma câmera encontrada. Verifique se a câmera está ligada e no mesmo Wi-Fi deste celular, ou adicione pelo endereço IP.',
  'Unknown': 'Desconhecida',
  '✓ Added': '✓ Adicionada',
  'Add': 'Adicionar',
  'Also answers at {ips}': 'Também responde em {ips}',
  'No network connection found. Connect to the Wi-Fi the cameras are on.':
      'Nenhuma conexão de rede encontrada. Conecte-se ao Wi-Fi das câmeras.',
  'Asking cameras to identify themselves…': 'Pedindo para as câmeras se identificarem…',
  'Checking {n} addresses on {nets}…': 'Verificando {n} endereços em {nets}…',
  'Identifying cameras…': 'Identificando câmeras…',
  // position correction (lining a saved position up with its picture)
  'Show the correction on the picture': 'Ver correção na imagem',
  "While a saved position is being lined up with its picture, draw the picture's outline and the remaining error over the video.":
      'Enquanto uma posição salva é acertada pela foto, mostra o contorno da foto e o erro que falta por cima do vídeo.',
  '“{name}” lined up': '“{name}” no lugar',
  '“{name}”: view not recognised': '“{name}”: imagem não reconhecida',
  '“{name}”: nearly there': '“{name}”: quase lá',
  '“{name}”: video froze': '“{name}”: o vídeo travou',
  '“{name}”: no picture': '“{name}”: sem imagem',
  'Correction stopped': 'Correção interrompida',
  'going to the position…': 'indo para a posição…',
  'comparing with the picture…': 'comparando com a foto…',
  'nudging the camera…': 'ajustando a câmera…',
  'waiting for the video to catch up…': 'esperando o vídeo atualizar…',
  'Lining up “{name}”': 'Acertando “{name}”',
  'step {n}': 'passo {n}',
  'off by {p}%': 'erro de {p}%',
  'Lining up “{name}” with its picture…': 'Acertando “{name}” pela foto…',
  '“{name}”: lined up with its picture.': '“{name}”: posição corrigida pela foto.',
  '“{name}”: already in place.': '“{name}”: já está no lugar.',
  "“{name}”: couldn't recognise the view. Point the camera by hand and use Update.":
      '“{name}”: não reconheci a imagem. Aponte a câmera manualmente e use Atualizar.',
  "“{name}”: nearly there; couldn't line it up exactly.": '“{name}”: quase lá; não consegui acertar exatamente.',
  '“{name}”: no live picture to check the position.': '“{name}”: sem imagem ao vivo para conferir a posição.',
  "“{name}”: the video froze, so the position couldn't be checked.":
      '“{name}”: o vídeo travou, então não deu para conferir a posição.',
  "No picture was kept: the video isn't playing.": 'Nenhuma foto guardada: o vídeo não está passando.',
  // cloud relay
  'Cloud relay': 'Relay na nuvem',
  "Watch your cameras away from home through your own server. The app uses it only when a camera can't be reached directly.":
      'Veja suas câmeras fora de casa pelo seu próprio servidor. O app só usa o relay quando não alcança a câmera diretamente.',
  'Relay address': 'Endereço do relay',
  'Key': 'Chave',
  'Test': 'Testar',
  'Turn off': 'Desligar',
  'Checking the relay…': 'Verificando o relay…',
  'The relay answers, but has no cameras yet.': 'O relay responde, mas ainda não tem câmeras.',
  'The relay answers. Cameras on it: {names}': 'O relay responde. Câmeras nele: {names}',
  'The relay refused the key.': 'O relay recusou a chave.',
  "Couldn't reach the relay: {reason}": 'Não foi possível acessar o relay: {reason}',
  'Through the cloud relay': 'Pelo relay na nuvem',
};
