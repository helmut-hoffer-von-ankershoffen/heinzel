// What is read again once a connector's account came, went or got another name.
import type { QueryClient } from "@tanstack/react-query";
import { keys } from "@/api/keys";

export function accountsChanged(client: QueryClient) {
  void client.invalidateQueries({ queryKey: keys.system.connector.accesses });
  void client.invalidateQueries({ queryKey: keys.system.connector.list });
  void client.invalidateQueries({ queryKey: keys.system.config.show }); // the first and the last change what serves mail
  void client.invalidateQueries({ queryKey: keys.org.everyWeek });
  void client.invalidateQueries({ queryKey: keys.org.agenda });
  void client.invalidateQueries({ queryKey: keys.org.calendars }); // the card before a yes names them
}
