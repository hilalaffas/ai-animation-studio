// Next.js 16 ships a native flat config; FlatCompat("next/...") crashes with
// "Converting circular structure to JSON".
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";

const eslintConfig = [...nextVitals, ...nextTs];

export default eslintConfig;
