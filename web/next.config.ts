import type { NextConfig } from "next";

const dev = process.env.NODE_ENV === "development";

// The build is a folder of plain files that the Python app serves, so a factory computer needs no Node.js.
// While you work on the interface, `npm run dev` sends the data requests on to the Python app.
const config: NextConfig = dev
  ? { async rewrites() { return [{ source: "/api/:path*", destination: `${process.env.SENSOR_CHECK_API ?? "http://127.0.0.1:8000"}/api/:path*` }]; } }
  : { output: "export" };

export default config;
