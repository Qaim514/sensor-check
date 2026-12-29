import {
  iconAdd, iconAlarmBell, iconArrowDown, iconArrowUp, iconBarchart, iconCheck, iconChevronDownSmall, iconChevronLeftSmall, iconChevronRightSmall, iconClear, iconClock, iconClose, iconCogwheel, iconCoins, iconConnections, iconContextMenu, iconControlSwitch, iconCopy,
  iconDashboard, iconDeviceFan, iconDownload, iconDrop, iconElectricalEnergy, iconError, iconEye, iconFilter, iconGauge, iconHistory, iconImport, iconInfo, iconLinechart, iconLink, iconLogOut, iconMaintenance, iconAppMenu, iconMinus, iconMoon, iconPlay, iconPowerSupply,
  iconPrint, iconSearch, iconSensor, iconSun, iconThermometer, iconTrashcan, iconTrendUpward, iconUserGroup, iconWarning, iconWaveform, iconWlanWarning,
} from "@siemens/ix-icons/icons";
import type { CSSProperties } from "react";

/** Icons from Siemens iX, the open icon set for industrial software (MIT). */
const GLYPHS: Record<string, string> = {
  overview: iconDashboard, alarms: iconAlarmBell, tickets: iconMaintenance, savings: iconCoins, history: iconHistory, connections: iconConnections, people: iconUserGroup, settings: iconCogwheel,
  search: iconSearch, day: iconSun, night: iconMoon, close: iconClose, plus: iconAdd, minus: iconMinus, left: iconChevronLeftSmall, right: iconChevronRightSmall, down: iconChevronDownSmall, menu: iconAppMenu, more: iconContextMenu, up: iconArrowUp, below: iconArrowDown,
  file: iconImport, download: iconDownload, print: iconPrint, link: iconLink, try: iconPlay, check: iconCheck, copy: iconCopy, out: iconLogOut, remove: iconTrashcan, filter: iconFilter, clear: iconClear, info: iconInfo,
  repair: iconMaintenance, wrong: iconError, chart: iconLinechart, seen: iconEye, alarm: iconWarning, early: iconTrendUpward, silent: iconWlanWarning, fault: iconSensor, bars: iconBarchart,
  electric: iconElectricalEnergy, pressure: iconGauge, heat: iconThermometer, fan: iconDeviceFan, energy: iconPowerSupply, shake: iconWaveform, liquid: iconDrop, onoff: iconControlSwitch, time: iconClock, value: iconLinechart,
};

/** As a mask every shape needs a fill, which the set leaves to its own component. */
const MASKS = Object.fromEntries(Object.entries(GLYPHS).map(([k, v]) => [k, `url("data:image/svg+xml,${encodeURIComponent(v.replace(/^[^,]*,/, "").replace(/ fill='none'/g, ""))}")`]));

export function Icon({ name, size = 16 }: { name: string; size?: number }) {
  return <span className="icon" aria-hidden="true" style={{ "--i": MASKS[name] ?? MASKS.value, width: size, height: size } as CSSProperties} />;
}
