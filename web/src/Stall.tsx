/** The picture on the first page: a shop on the phone with Dubash, bargaining over chairs. */
export function Stall() {
  const chair = (x: number, y: number) => (
    <g key={`${x} ${y}`} transform={`translate(${x} ${y}) scale(1.3)`}>
      <path d="M14 0h52q8 0 8 8l-5 50H11L6 8q0-8 8-8z" fill="#e4175c" />
      <path
        d="M24 12h32M23 24h34M22 36h36"
        stroke="#fff"
        strokeWidth="5"
        strokeLinecap="round"
        opacity=".55"
      />
      <path d="M4 56h72l5 14H-1z" fill="#b90d46" />
    </g>
  );
  return (
    <svg
      className="stall"
      viewBox="0 0 620 560"
      role="img"
      aria-label="A shopkeeper on the phone. The price of a chair falls from 720 to 680 rupees."
    >
      <ellipse cx="320" cy="530" rx="300" ry="22" fill="#2b1150" opacity=".16" />
      <path d="M70 170h480v350H70z" fill="#4a2180" />
      <path d="M70 170h480v60H70z" fill="#2b1150" opacity=".45" />
      <path d="M92 292h170" stroke="#2b1150" strokeWidth="10" />
      {[104, 148, 192].map((x, at) => (
        <g key={x}>
          <rect
            x={x}
            y={246 - at * 4}
            width="32"
            height={42 + at * 4}
            rx="6"
            fill={["#ffd23f", "#fff", "#ff8a3d"][at]}
          />
        </g>
      ))}
      {/* The shopkeeper */}
      <path d="M306 440q0-110 92-110t92 110z" fill="#fff" />
      <path d="M398 330l-22 20 22 34 22-34z" fill="#ffd9b8" />
      <path d="M398 384v56" stroke="#d9cfe6" strokeWidth="4" />
      <rect x="380" y="300" width="36" height="44" rx="16" fill="#a85f32" />
      <ellipse cx="398" cy="262" rx="50" ry="56" fill="#c47a45" />
      <path d="M346 258q-6-66 54-66 56 0 50 62-8-30-34-34-40 0-70 38z" fill="#1d0b38" />
      <path d="M370 284q14-12 28-2 14-10 28 2-6 14-28 6-22 8-28-6z" fill="#1d0b38" />
      <path
        d="M384 303q14 9 28 0"
        stroke="#7a3a1b"
        strokeWidth="4"
        fill="none"
        strokeLinecap="round"
      />
      <circle cx="380" cy="258" r="5" fill="#1d0b38" />
      <circle cx="418" cy="258" r="5" fill="#1d0b38" />
      <path d="M490 440q8-70-22-116l-22-34-20 14 22 48z" fill="#efe8f7" />
      <rect
        x="434"
        y="234"
        width="24"
        height="70"
        rx="9"
        fill="#1d0b38"
        transform="rotate(10 446 268)"
      />
      <path d="M432 292q18-14 32 2l-6 22q-14 8-24-4z" fill="#c47a45" />
      {/* Counter and chairs */}
      <path d="M50 432h520v92H50z" fill="#ff8a3d" />
      <path d="M50 432h520v18H50z" fill="#ffb27a" />
      <path d="M36 420h548v20H36z" fill="#2b1150" />
      {[329, 317, 305].map((y) => chair(126, y))}
      <text x="310" y="501" textAnchor="middle" className="sign">
        कुर्सियाँ · CHAIRS
      </text>
      {/* Awning */}
      <path d="M58 92h504l34 84H24z" fill="#fff" />
      {[0, 2, 4, 6].map((at) => (
        <path
          key={at}
          d={`M${58 + at * 72} 92h72l${(at + 1) * 9.7 - 34} 84h-81.7z`}
          fill="#e4175c"
        />
      ))}
      {[0, 1, 2, 3, 4, 5, 6].map((at) => (
        <path
          key={at}
          d={`M${24 + at * 81.7} 175h81.7v8a40.8 30 0 0 1-81.7 0z`}
          fill={at % 2 ? "#f3e8f0" : "#c60f4c"}
        />
      ))}
      <rect x="50" y="78" width="520" height="18" rx="9" fill="#2b1150" />
      {/* The bargain */}
      <g className="price">
        <path
          d="M54 6h186q18 0 18 18v52q0 18-18 18h-94l-26 30 2-30H54q-18 0-18-18V24q0-18 18-18z"
          fill="#fff"
        />
        <text x="147" y="66" textAnchor="middle" className="was">
          ₹720
        </text>
        <path d="M84 52h126" stroke="#e4175c" strokeWidth="7" strokeLinecap="round" />
        <path
          d="M372 22h196q18 0 18 18v64q0 18-18 18h-52l4 34-34-34H372q-18 0-18-18V40q0-18 18-18z"
          fill="#2b1150"
        />
        <text x="470" y="91" textAnchor="middle" className="now">
          ₹680
        </text>
      </g>
    </svg>
  );
}
