// Network for Espressif's QEMU, which has a virtual Ethernet card but no Wi-Fi. Used by tests/test_emulator.py,
// never flashed to a board. The driver (esp_eth_mac_openeth.c) is part of ESP-IDF; the test downloads it.
#pragma once
#include <Network.h>
#include <esp_eth.h>
#include <esp_eth_mac_openeth.h>
#include <esp_event.h>
#include <esp_netif.h>
#include "emulator_secrets.h"

static volatile bool emulatorHasIp = false;

void linkBegin() {
  Network.begin();
  esp_netif_config_t cfg = ESP_NETIF_DEFAULT_ETH();
  esp_netif_t *netif = esp_netif_new(&cfg);
  eth_mac_config_t macCfg = ETH_MAC_DEFAULT_CONFIG();
  eth_phy_config_t phyCfg = ETH_PHY_DEFAULT_CONFIG();
  phyCfg.autonego_timeout_ms = 100;
  esp_eth_config_t ethCfg = ETH_DEFAULT_CONFIG(esp_eth_mac_new_openeth(&macCfg), esp_eth_phy_new_generic(&phyCfg));
  esp_eth_handle_t eth = nullptr;
  ESP_ERROR_CHECK(esp_eth_driver_install(&ethCfg, &eth));
  uint8_t mac[6] = {0x02, 0, 0, 0, 0, 1};
  esp_eth_ioctl(eth, ETH_CMD_S_MAC_ADDR, mac);
  ESP_ERROR_CHECK(esp_netif_attach(netif, esp_eth_new_netif_glue(eth)));
  esp_event_handler_register(IP_EVENT, IP_EVENT_ETH_GOT_IP,
                             [](void *, esp_event_base_t, int32_t, void *) { emulatorHasIp = true; }, nullptr);
  ESP_ERROR_CHECK(esp_eth_start(eth));
}
bool linkUp() { return emulatorHasIp; }
void linkRetry() {}
int linkRssi() { return 0; }
