# SolarView para Home Assistant (HACS)

Integração customizada para importar histórico e monitorar usinas fotovoltaicas SolarView no Home Assistant e no Painel de Energia.

## Instalação via HACS
1. No Home Assistant, abra **HACS → menu (⋮) → Repositórios personalizados**.
2. Adicione a URL deste repositório com a categoria **Integração** e instale **SolarView**.
3. Reinicie o Home Assistant.
4. Vá em **Configurações → Dispositivos e Serviços → Adicionar Integração → SolarView** e informe o cookie `ckTkU`.

## Renovação do token em 1 clique (Bookmarklet)
Nas opções da integração (**Configurar**), copie a URL do Webhook exibida e crie um favorito no navegador com o conteúdo do arquivo `bookmarklet.js`, substituindo `COLE_A_URL_DO_WEBHOOK_AQUI` pela URL do seu Home Assistant.

## Carga histórica (Painel de Energia)
Execute a ação `solarview.import_history` em **Ferramentas do Desenvolvedor → Ações**:
- **Modo automático (`auto`)**: lê arquivos JSON em `/config/solarview_import/` se existirem; caso contrário, busca via API em lotes de 90 dias a partir da data de instalação (`consumerUnitInstallDate`, personalizável nas Opções).
- Em **Configurações → Painéis → Energia → Produção solar**, selecione a estatística externa `SolarView <Nome> (Inversor <ID>)`.
